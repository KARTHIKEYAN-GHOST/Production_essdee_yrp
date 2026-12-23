from unittest import TestCase
from unittest.mock import MagicMock, patch

import frappe

from essdee_yrp.planning.dashboard import dashboard, ladder, production_orders

PREFIX = "_TEST-PDTA-"


def make_lot(name, ppo, item="ITEM-A"):
	return {"name": name, "production_order": ppo, "item": item, "total_order_quantity": 100}


def make_summary(status="In sewing", rank=1000, qty=100, cut=0):
	return {
		"status": status,
		"status_rank": rank,
		"purchase_split": None,
		"qty": qty,
		"is_set": False,
		**dict.fromkeys(dashboard.ZERO_FIGURES, 0.0),
		"cut": cut,
	}


def make_ppo(item="ITEM-A", pieces=100, shares=None):
	return {
		"delivery": "2026-10-15",
		"item": item,
		"item_name": item,
		"boxes": 10,
		"pieces": pieces,
		"lot_shares": shares or {},
	}


class TestGetTimeAndActions(TestCase):
	def setUp(self):
		records = [
			(f"{PREFIX}TA-1", "SD YRP Lot", f"{PREFIX}LOT-ACTIVE", 0, "In Progress"),
			(f"{PREFIX}TA-2", "SD YRP Lot", f"{PREFIX}LOT-SUBMITTED", 1, "In Progress"),
			(f"{PREFIX}TA-3", "SD YRP Lot", f"{PREFIX}LOT-CANCELLED", 2, "In Progress"),
			(f"{PREFIX}TA-4", "YRP Production Order", f"{PREFIX}PPO-ACTIVE", 0, "In Progress"),
			(f"{PREFIX}TA-5", "YRP Production Order", f"{PREFIX}PPO-CANCELLED", 2, "In Progress"),
		]
		for name, against, against_id, docstatus, status in records:
			frappe.db.sql(
				"""insert into `tabSD YRP Time and Action`
				(name, against, against_id, docstatus, status)
				values (%s, %s, %s, %s, %s)""",
				(name, against, against_id, docstatus, status),
			)

	def tearDown(self):
		frappe.db.rollback()

	def test_returns_non_cancelled_tas_and_excludes_cancelled(self):
		lots = set(
			production_orders.get_time_and_action_summaries(
				production_orders.LOT,
				[f"{PREFIX}LOT-ACTIVE", f"{PREFIX}LOT-SUBMITTED", f"{PREFIX}LOT-CANCELLED", f"{PREFIX}LOT-NONE"],
			)
		)
		self.assertEqual(lots, {f"{PREFIX}LOT-ACTIVE", f"{PREFIX}LOT-SUBMITTED"})

		ppos = set(
			production_orders.get_time_and_action_summaries(
				production_orders.PPO,
				[f"{PREFIX}PPO-ACTIVE", f"{PREFIX}PPO-CANCELLED", f"{PREFIX}PPO-NONE"],
			)
		)
		self.assertEqual(ppos, {f"{PREFIX}PPO-ACTIVE"})

	def test_empty_input_makes_no_query(self):
		with patch("frappe.db.sql") as sql:
			self.assertEqual(production_orders.get_time_and_action_summaries(production_orders.LOT, []), {})
			self.assertEqual(
				production_orders.get_time_and_action_summaries(production_orders.PPO, [None, ""]), {}
			)
		sql.assert_not_called()


class TestTaNotCreatedClassification(TestCase):
	def setUp(self):
		# Insert real T&A rows to exercise DB filtering (including cancelled docstatus=2).
		records = [
			(f"{PREFIX}TA-LOT-OK", "SD YRP Lot", f"{PREFIX}L-WITH-TA", 0, "In Progress"),
			(f"{PREFIX}TA-LOT-CAN", "SD YRP Lot", f"{PREFIX}L-CANCELLED-TA", 2, "In Progress"),
			# PPO-WITH-LOT-AND-PPO-TA has a T&A on the PPO, but its linked lot has no Lot T&A.
			(f"{PREFIX}TA-PPO-OLD", "YRP Production Order", f"{PREFIX}PPO-HAS-LOT-AND-PPO-TA", 0, "In Progress"),
			(f"{PREFIX}TA-PPO-OK", "YRP Production Order", f"{PREFIX}PPO-NOLOT-WITH-TA", 0, "In Progress"),
			(f"{PREFIX}TA-PPO-CAN", "YRP Production Order", f"{PREFIX}PPO-NOLOT-CANCELLED-TA", 2, "In Progress"),
		]
		for name, against, against_id, docstatus, status in records:
			frappe.db.sql(
				"""insert into `tabSD YRP Time and Action`
				(name, against, against_id, docstatus, status)
				values (%s, %s, %s, %s, %s)""",
				(name, against, against_id, docstatus, status),
			)

	def tearDown(self):
		frappe.db.rollback()

	def get_rows(self):
		ppo_names = [
			f"{PREFIX}PPO-MIXED",
			f"{PREFIX}PPO-HAS-LOT-AND-PPO-TA",
			f"{PREFIX}PPO-DISPATCHED",
			f"{PREFIX}PPO-NOLOT-NO-TA",
			f"{PREFIX}PPO-NOLOT-PO-NO-TA",
			f"{PREFIX}PPO-NOLOT-WITH-TA",
			f"{PREFIX}PPO-NOLOT-CANCELLED-TA",
			f"{PREFIX}PPO-LOTS-CLOSED",
		]
		orders = [
			{"name": name, "delivery_date": "2026-10-15", "posting_date": "2026-10-01"}
			for name in ppo_names
		]
		lots = [
			make_lot(f"{PREFIX}L-WITH-TA", f"{PREFIX}PPO-MIXED"),
			make_lot(f"{PREFIX}L-NO-TA", f"{PREFIX}PPO-MIXED"),
			make_lot(f"{PREFIX}L-CANCELLED-TA", f"{PREFIX}PPO-MIXED"),
			make_lot(f"{PREFIX}L-ON-PPO-WITH-TA", f"{PREFIX}PPO-HAS-LOT-AND-PPO-TA"),
			make_lot(f"{PREFIX}L-DISPATCHED", f"{PREFIX}PPO-DISPATCHED"),
		]
		summaries = {
			f"{PREFIX}L-WITH-TA": make_summary("In sewing", 1000, qty=100),
			f"{PREFIX}L-NO-TA": make_summary("Knitting", 601, qty=200),
			f"{PREFIX}L-CANCELLED-TA": make_summary("No Work Order yet", 0, qty=50),
			f"{PREFIX}L-ON-PPO-WITH-TA": make_summary("PO Created", 400, qty=300),
			f"{PREFIX}L-DISPATCHED": make_summary("Dispatched", 1300, qty=400, cut=400),
		}
		ppos = {name: make_ppo(pieces=None) for name in ppo_names}
		ppos[f"{PREFIX}PPO-MIXED"] = make_ppo(
			pieces=350,
			shares={
				f"{PREFIX}L-WITH-TA": 100,
				f"{PREFIX}L-NO-TA": 200,
				f"{PREFIX}L-CANCELLED-TA": 50,
			},
		)
		ppos[f"{PREFIX}PPO-HAS-LOT-AND-PPO-TA"] = make_ppo(
			pieces=300, shares={f"{PREFIX}L-ON-PPO-WITH-TA": 300}
		)
		ppos[f"{PREFIX}PPO-DISPATCHED"] = make_ppo(pieces=400, shares={f"{PREFIX}L-DISPATCHED": 400})
		linked = {
			f"{PREFIX}PPO-LOTS-CLOSED": {f"{PREFIX}L-CLOSED": "Closed"},
		}
		purchase_orders = {
			f"{PREFIX}PPO-NOLOT-PO-NO-TA": [{"name": "PO-1", "status": "To Receive"}],
		}
		metrics = MagicMock(
			get_lot_quantity=lambda name: summaries[name]["qty"],
			get_summary=lambda name: summaries[name],
		)
		with (
			patch.object(dashboard.frappe, "get_list", return_value=orders),
			patch.object(dashboard, "get_lots", return_value=lots),
			patch.object(dashboard, "get_linked_lots", return_value=linked),
			patch.object(dashboard, "get_purchase_orders", return_value=purchase_orders),
			patch.object(
				dashboard,
				"get_lots_with_work_orders",
				return_value={f"{PREFIX}L-WITH-TA", f"{PREFIX}L-NO-TA", f"{PREFIX}L-DISPATCHED"},
			),
			patch.object(dashboard, "get_sewing_processes", return_value=[]),
			patch.object(dashboard, "LotMetrics", return_value=metrics),
			patch.object(dashboard, "get_ppo_details", return_value=ppos),
			patch.object(dashboard, "get_product_categories", return_value={}),
		):
			return dashboard.get_dashboard_data()["lots"]

	def test_lot_with_ta_is_not_counted(self):
		rows = self.get_rows()
		row = next(r for r in rows if r["lot"] == f"{PREFIX}L-WITH-TA")
		self.assertFalse(row["ta_not_created"])

	def test_lot_without_ta_is_counted_and_its_ppo_is_not_counted(self):
		rows = self.get_rows()
		row = next(r for r in rows if r["lot"] == f"{PREFIX}L-NO-TA")
		self.assertTrue(row["ta_not_created"])
		# PPO-MIXED has linked lots -> no PPO-only row exists for it
		self.assertEqual([r for r in rows if r["ppo"] == f"{PREFIX}PPO-MIXED" and r["lot"] is None], [])

	def test_cancelled_ta_counts_as_not_created_for_both_lot_and_ppo(self):
		rows = self.get_rows()
		lot_row = next(r for r in rows if r["lot"] == f"{PREFIX}L-CANCELLED-TA")
		ppo_row = next(r for r in rows if r["ppo"] == f"{PREFIX}PPO-NOLOT-CANCELLED-TA")
		self.assertTrue(lot_row["ta_not_created"])
		self.assertTrue(ppo_row["ta_not_created"])
		self.assertIsNone(ppo_row["lot"])

	def test_ppo_with_linked_lot_evaluates_only_the_lot_not_the_ppo_ta(self):
		rows = self.get_rows()
		matching = [r for r in rows if r["ppo"] == f"{PREFIX}PPO-HAS-LOT-AND-PPO-TA"]
		self.assertEqual([r["lot"] for r in matching], [f"{PREFIX}L-ON-PPO-WITH-TA"])
		self.assertTrue(matching[0]["ta_not_created"])

	def test_ppo_without_lot_counts_when_no_ta_and_skips_when_ppo_ta_exists(self):
		rows = self.get_rows()
		no_ta = next(r for r in rows if r["ppo"] == f"{PREFIX}PPO-NOLOT-NO-TA")
		po_no_ta = next(r for r in rows if r["ppo"] == f"{PREFIX}PPO-NOLOT-PO-NO-TA")
		with_ta = next(r for r in rows if r["ppo"] == f"{PREFIX}PPO-NOLOT-WITH-TA")
		self.assertEqual(no_ta["status"], ladder.LOT_NOT_LINKED)
		self.assertTrue(no_ta["ta_not_created"])
		self.assertEqual(po_no_ta["status"], ladder.LOT_NOT_LINKED_PO_CREATED)
		self.assertTrue(po_no_ta["ta_not_created"])
		self.assertFalse(with_ta["ta_not_created"])

	def test_dispatched_lot_and_closed_lots_ppo_are_excluded(self):
		rows = self.get_rows()
		dispatched = next(r for r in rows if r["lot"] == f"{PREFIX}L-DISPATCHED")
		closed_ppo = next(r for r in rows if r["ppo"] == f"{PREFIX}PPO-LOTS-CLOSED")
		self.assertFalse(dispatched["ta_not_created"])
		self.assertEqual(closed_ppo["status"], ladder.LOTS_CLOSED)
		self.assertFalse(closed_ppo["ta_not_created"])

	def test_exact_set_of_ta_not_created_rows(self):
		rows = self.get_rows()
		flagged = [(r["ppo"], r["lot"]) for r in rows if r["ta_not_created"]]
		self.assertEqual(
			flagged,
			[
				(f"{PREFIX}PPO-MIXED", f"{PREFIX}L-NO-TA"),
				(f"{PREFIX}PPO-MIXED", f"{PREFIX}L-CANCELLED-TA"),
				(f"{PREFIX}PPO-HAS-LOT-AND-PPO-TA", f"{PREFIX}L-ON-PPO-WITH-TA"),
				(f"{PREFIX}PPO-NOLOT-NO-TA", None),
				(f"{PREFIX}PPO-NOLOT-PO-NO-TA", None),
				(f"{PREFIX}PPO-NOLOT-CANCELLED-TA", None),
			],
		)
