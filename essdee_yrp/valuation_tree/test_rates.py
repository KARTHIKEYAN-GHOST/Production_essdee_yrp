from unittest import TestCase

import frappe

from essdee_yrp.valuation_tree.rates import RateBuildUp

GRN = "YRP Goods Received Note"
ISSUES = {
	"I-yarn": ("Yarn", "Kg"),
	"I-cloth": ("VEST-Cloth", "Kg"),
	"I-panel": ("VEST-Panel", "Pieces"),
	"I-sticker": ("Sticker", "Nos"),
	"I-rib": ("VEST-Rib", "Kg"),
	"I-loose": ("VEST-Loose Piece-M", "Pieces"),
	"I-box": ("Box", "Nos"),
}


def node(key, kind, item, stage, voucher, qty, value, own, children=(), uom="Pieces", posting="01"):
	return {
		"id": key,
		"kind": kind,
		"item": item,
		"item_group": "M_Purchase - Yarn" if item == "Yarn" else "",
		"stage": stage,
		"voucher_type": GRN,
		"voucher_no": voucher,
		"against": "",
		"against_id": "",
		"uom": uom,
		"posting": f"2026-11-{posting} 10:00:00",
		"qty": qty,
		"value": value,
		"own": own,
		"info": {},
		"children": list(children),
	}


def edge(key, fraction, issue, link="production", via=()):
	return {"id": key, "fraction": fraction, "link": link, "issue": issue, "via": list(via)}


class FakeReader:
	def sle(self, name):
		if name == "piece":
			return frappe._dict(name=name, item="VEST-M", uom="Pieces", qty=15)
		item, uom = ISSUES[name]
		return frappe._dict(name=name, item=item, uom=uom)

	def outputs_of(self, issue):
		return ["piece"]

	def voucher(self, voucher_type, voucher_no):
		return frappe._dict()


class FakeGraph:
	"""Yarn → knitting → cutting (panels + rib) → stitching (rib absorbed at WO close) → packing per box of 5."""

	def __init__(self):
		self.reader = FakeReader()
		self.is_accessory = lambda item: item in ("Sticker", "Box")
		dc = {"voucher_type": "YRP Delivery Challan", "voucher_no": "DC-1", "from": "S", "to": "P"}
		nodes = [
			node(
				"yarn",
				"purchase",
				"Yarn",
				"Purchase",
				"GRN-Y",
				10,
				3200,
				{"material": 3000, "pi": 200},
				uom="Kg",
			),
			node(
				"sticker",
				"purchase",
				"Sticker",
				"Purchase",
				"GRN-S",
				100,
				50,
				{"accessories": 40, "pi": 10},
				uom="Nos",
			),
			node("box", "purchase", "Box", "Purchase", "GRN-B", 3, 30, {"accessories": 30}, uom="Nos"),
			node(
				"cloth",
				"production",
				"VEST-Cloth",
				"Knitting",
				"GRN-K",
				10,
				3400,
				{"process": 200},
				[edge("yarn", 1, "I-yarn")],
				"Kg",
				"02",
			),
			node(
				"panel",
				"production",
				"VEST-Panel",
				"Cutting",
				"GRN-C",
				30,
				3120,
				{"process": 60},
				[edge("cloth", 0.9, "I-cloth")],
				posting="03",
			),
			node(
				"rib",
				"production",
				"VEST-Rib",
				"Cutting",
				"GRN-C",
				1,
				342,
				{"process": 2},
				[edge("cloth", 0.1, "I-cloth")],
				"Kg",
				"03",
			),
			node(
				"piece",
				"production",
				"VEST-M",
				"Stitching",
				"GRN-ST",
				15,
				3627,
				{"process": 150},
				[
					edge("panel", 1, "I-panel"),
					edge("sticker", 0.3, "I-sticker"),
					edge("rib", 1, "I-rib", "wo_close"),
				],
				posting="04",
			),
			node(
				"pack",
				"production",
				"VEST-M",
				"Ironing and Packing",
				"GRN-P",
				15,
				3702,
				{"process": 45},
				[edge("piece", 1, "I-loose", via=[dc]), edge("box", 1, "I-box")],
				posting="05",
			),
		]
		self.nodes = {item["id"]: item for item in nodes}

	def edges_for_issue(self, sle, share, link):
		return [edge("rib", 1, sle.name, link)]


class TestRateBuildUp(TestCase):
	@classmethod
	def setUpClass(cls):
		cls.result = RateBuildUp(FakeGraph(), FakeGraph().reader, "VEST", ["pack"], pieces_per_box=5).build()
		cls.sections = {section["title"]: section for section in cls.result["sections"]}

	def row(self, section, item):
		return next(row for row in self.sections[section]["rows"] if row["item"] == item)

	def test_sections_follow_the_flow_and_skip_accessory_purchases(self):
		self.assertEqual(
			[section["title"] for section in self.result["sections"]],
			["Yarn purchase", "Knitting", "Cutting", "Stitching", "Ironing and Packing"],
		)

	def test_every_row_builds_up_to_its_rate_out(self):
		for section in self.result["sections"]:
			for row in section["rows"]:
				adds = row["process"] + row["accessories"] + row["pi"] + row["wo_close"] + row["unattributed"]
				self.assertAlmostEqual(row["rate_in"] + adds, row["rate_out"], places=9)
				self.assertAlmostEqual(
					row["purchase_rate"] + sum(line["amount"] for line in row["inputs"]),
					row["rate_in"],
					places=9,
				)
				self.assertAlmostEqual(row["qty"] * row["rate_out"], row["total"], places=9)

	def test_purchase_rate_and_pi_are_per_kg(self):
		yarn = self.row("Yarn purchase", "Yarn")
		self.assertEqual((yarn["rate_in"], yarn["pi"], yarn["rate_out"]), (300, 20, 320))
		self.assertIn("₹20.00/kg higher", self.sections["Yarn purchase"]["notes"][0])

	def test_wo_close_input_is_a_column_not_an_input(self):
		piece = self.row("Stitching", "M")
		self.assertEqual([line["item"] for line in piece["inputs"]], ["Panel"])
		self.assertAlmostEqual(piece["inputs"][0]["qty"], 2)
		self.assertAlmostEqual(piece["rate_in"], 208)
		self.assertAlmostEqual(piece["wo_close"], 342 / 15)
		self.assertAlmostEqual(piece["accessories"], 1)
		self.assertEqual(self.row("Cutting", "Rib")["to"], [{"stage": "Stitching", "wo_close": True}])
		note = " ".join(self.sections["Stitching"]["notes"])
		self.assertIn("Rib 1 kg = ₹342.00 ÷ 15 pc = ₹22.80/pc", note)

	def test_packing_is_valued_per_box_from_the_loose_piece_transfer(self):
		section = self.sections["Ironing and Packing"]
		box = section["rows"][0]
		self.assertEqual((box["qty"], box["uom_label"], box["pieces"]), (3, "box (5 pcs)", 15))
		self.assertAlmostEqual(box["rate_in"], 5 * 3627 / 15)
		self.assertAlmostEqual(box["process"], 15)
		self.assertAlmostEqual(box["accessories"], 10)
		self.assertAlmostEqual(box["rate_out"], 1234)
		self.assertAlmostEqual(box["rate_out_piece"], 1234 / 5)
		loose = box["inputs"][0]
		self.assertEqual((loose["item"], loose["voucher"], loose["qty"]), ("Loose Piece-M", "DC-1", 5))
		self.assertEqual([source["item"] for source in loose["sources"]], ["M"])
		self.assertEqual(section["accessories"][0]["per_unit"], 1)
		self.assertIn("box of 5 pieces", " ".join(section["notes"]))

	def test_root_total_equals_root_ledger_value(self):
		self.assertAlmostEqual(self.result["root_total"], 3702, places=9)
		self.assertFalse(self.result["has_unattributed"])

	def test_cutting_note_converts_kg_to_panels(self):
		self.assertIn(
			"₹340.00/kg × 0.3 kg per pc = ₹102.00 per pc", " ".join(self.sections["Cutting"]["notes"])
		)


class TestMaterialIssueRateBuildUp(TestCase):
	"""WO-2627-00477 shape: 3 Material Issues of the same Cone drawing from one PO GRN, plus a leftover."""

	def test_multiple_material_issues_from_same_purchase_stay_in_wo_close_without_purchase_section(self):
		from unittest.mock import patch

		from essdee_yrp.valuation_tree.graph import edge as graph_edge
		from essdee_yrp.valuation_tree.graph import merge_edges

		cone_sle = frappe._dict(name="cone-po", item="Cone-2-Navy", uom="Nos", qty=100)
		issues = {
			"I-panel": frappe._dict(
				name="I-panel", item="VEST-Panel", uom="Pieces", voucher_type=GRN, voucher_no="GRN-ST"
			),
			"I-rib": frappe._dict(
				name="I-rib",
				item="VEST-Rib",
				uom="Kg",
				voucher_type="YRP Work Order",
				voucher_no="WO-ST",
				posting_date="2026-06-25",
			),
			"I-mi-1": frappe._dict(
				name="I-mi-1",
				item="Cone-2-Navy",
				uom="Nos",
				voucher_type="YRP Stock Entry",
				voucher_no="STE-2026-10448",
				posting_date="2026-06-12",
			),
			"I-mi-2": frappe._dict(
				name="I-mi-2",
				item="Cone-2-Navy",
				uom="Nos",
				voucher_type="YRP Stock Entry",
				voucher_no="STE-2026-10535",
				posting_date="2026-06-15",
			),
			"I-mi-3": frappe._dict(
				name="I-mi-3",
				item="Cone-2-Navy",
				uom="Nos",
				voucher_type="YRP Stock Entry",
				voucher_no="STE-2026-11000",
				posting_date="2026-06-22",
			),
		}

		class Reader:
			def sle(self, name):
				if name == "piece":
					return frappe._dict(name=name, item="VEST-M", uom="Pieces", qty=10)
				if name == "cone-po":
					return cone_sle
				return issues[name]

			def outputs_of(self, issue):
				return ["piece"]

			def voucher(self, voucher_type, voucher_no):
				if voucher_type == "YRP Stock Entry":
					return frappe._dict(purpose="Material Issue")
				return frappe._dict()

		cone_node = node(
			"cone-po",
			"purchase",
			"Cone-2-Navy",
			"Purchase",
			"GRN-CONE",
			100,
			4400,
			{"material": 4400},
			uom="Nos",
		)
		cone_node["item_group"] = "M_Purchase Accessories"
		panel_node = node("panel", "purchase", "VEST-Panel", "Purchase", "GRN-P", 20, 1000, {"material": 1000})
		rib_node = node("rib", "purchase", "VEST-Rib", "Purchase", "GRN-R", 1, 200, {"material": 200}, uom="Kg")
		# Merge 3 Material Issue edges drawing from the SAME cone_node (19 + 40 + 15 = 74 cones @ 44 = 3256)
		raw_edges = [
			graph_edge(panel_node, 1.0, "production", issues["I-panel"]),
			graph_edge(rib_node, 1.0, "wo_close", issues["I-rib"]),
			graph_edge(cone_node, 0.19, "wo_close", issues["I-mi-1"]),
			graph_edge(cone_node, 0.40, "wo_close", issues["I-mi-2"]),
			graph_edge(cone_node, 0.15, "wo_close", issues["I-mi-3"]),
		]
		piece_node = node(
			"piece",
			"production",
			"VEST-M",
			"Stitching",
			"GRN-ST",
			10,
			4556,
			{"process": 100},
			merge_edges(raw_edges),
			posting="04",
		)
		piece_node["against"] = "YRP Work Order"
		piece_node["against_id"] = "WO-ST"

		class Graph:
			def __init__(self):
				self.reader = Reader()
				self.is_accessory = lambda item: False
				self.nodes = {n["id"]: n for n in (cone_node, panel_node, rib_node, piece_node)}

			def edges_for_issue(self, sle, share, link):
				frac = {"I-rib": 1.0, "I-mi-1": 0.19, "I-mi-2": 0.40, "I-mi-3": 0.15}[sle.name]
				target = rib_node if sle.name == "I-rib" else cone_node
				return [graph_edge(target, frac * share, link, sle)]

		def fake_get_all(doctype, filters=None, **kwargs):
			if doctype == "YRP Stock Entry":
				return [
					frappe._dict(name="STE-2026-10448", purpose="Material Issue"),
					frappe._dict(name="STE-2026-10535", purpose="Material Issue"),
					frappe._dict(name="STE-2026-11000", purpose="Material Issue"),
				]
			return []

		def fake_get_value(doctype, name, fields=None, **kwargs):
			if doctype == "YRP Work Order":
				return frappe._dict(name=name, supplier="S-1", supplier_name="Stitcher", status="Closed", close_reason="NA", sd_close_reason="NA")
			if doctype == "YRP Stock Entry":
				return frappe._dict(purpose="Material Issue", against_id="WO-ST", posting_date="2026-06-12")
			return frappe._dict()

		with (
			patch.object(frappe, "get_all", side_effect=fake_get_all),
			patch.object(frappe.db, "get_value", side_effect=fake_get_value),
			patch.object(frappe, "get_meta", return_value=frappe._dict(has_field=lambda f: True)),
		):
			result = RateBuildUp(Graph(), Graph().reader, "VEST", ["piece"]).build()

		titles = [s["title"] for s in result["sections"]]
		self.assertNotIn("Purchase Accessories purchase", titles)
		stitching = next(s for s in result["sections"] if s["title"] == "Stitching")
		row = stitching["rows"][0]
		# 200 (rib) + 3256 (cones) = 3456 / 10 pcs = 345.60 per pc
		self.assertAlmostEqual(row["wo_close"], 345.60, places=6)
		self.assertAlmostEqual(result["root_total"], 4556.0, places=6)
		# Doc chips label Material Issue accurately, NOT "Transfer".
		mi_docs = [d for d in stitching["docs"] if d["doctype"] == "YRP Stock Entry"]
		self.assertEqual([d["label"] for d in mi_docs], ["Material Issue", "Material Issue", "Material Issue"])
		# wo_inputs has all 3 Material Issues with Stock Entry number and Material Issue label, plus leftover Rib.
		mi_inputs = [line for line in row["wo_inputs"] if line.get("kind") == "material_issue"]
		self.assertEqual(sorted(line["voucher"] for line in mi_inputs), ["STE-2026-10448", "STE-2026-10535", "STE-2026-11000"])
		self.assertAlmostEqual(sum(line["total"] for line in mi_inputs), 3256.0, places=2)
		# Notes include leftover wording AND all 3 Material Issue entries with DD-MM-YYYY dates, never "returned" for cones.
		notes_text = " ".join(stitching["notes"])
		self.assertIn("unused inputs absorbed", notes_text)
		self.assertIn("Rib 1 kg = ₹200.00", notes_text)
		self.assertIn("Material Issue", notes_text)
		self.assertIn("STE-10448", notes_text)
		self.assertIn("STE-10535", notes_text)
		self.assertIn("STE-11000", notes_text)
		self.assertIn("12-06-2026", notes_text)
		self.assertIn("₹3,256.00", notes_text)
		all_notes = " ".join(n for s in result["sections"] for n in s["notes"])
		self.assertNotIn("Cone-2-Navy", " ".join(n for n in all_notes.split(".") if "returned" in n))
