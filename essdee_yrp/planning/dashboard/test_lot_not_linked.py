from unittest import TestCase
from unittest.mock import MagicMock, patch

import frappe

from essdee_yrp.planning.dashboard import dashboard, ladder, production_orders

TA_PREFIX = "_TEST-PDLNL-"

LOT = {"name": "L-1", "production_order": "PPO-1", "item": "ITEM-A", "total_order_quantity": 10}
SUMMARY = {
	"status": "In sewing",
	"status_rank": 600,
	"purchase_split": None,
	"qty": 10,
	"is_set": False,
	**dict.fromkeys(dashboard.ZERO_FIGURES, 0.0),
}
PPOS = {
	"PPO-1": {
		"delivery": "2026-10-01",
		"item": "ITEM-A",
		"item_name": "A",
		"boxes": 1,
		"pieces": 10,
		"lot_shares": {"L-1": 10},
	},
	"PPO-3": {
		"delivery": "2026-10-20",
		"item": "ITEM-C",
		"item_name": "C",
		"boxes": 1,
		"pieces": 5,
		"lot_shares": {},
	},
	"PPO-2": {
		"delivery": "2026-10-15",
		"item": "ITEM-V",
		"item_name": "Casual Designer Vest - 7",
		"boxes": 4000,
		"pieces": None,
		"lot_shares": {},
	},
	"PPO-4": {
		"delivery": "2026-11-20",
		"item": "ITEM-D",
		"item_name": "D",
		"boxes": 1,
		"pieces": 7,
		"lot_shares": {},
	},
}


LINKED = {"PPO-1": {"L-1": "Open"}, "PPO-3": {"L-3/1": "Closed", "L-3/2": "Close"}}
PURCHASE_ORDERS = {"PPO-4": [{"name": "PO-1", "status": "To Receive"}, {"name": "PO-2", "status": "Draft"}]}


class TestLotNotLinked(TestCase):
	def get_rows(self):
		orders = [
			{"name": name, "delivery_date": None, "posting_date": "2026-10-31"}
			for name in ("PPO-1", "PPO-2", "PPO-3", "PPO-4")
		]
		with (
			patch.object(dashboard.frappe, "get_list", return_value=orders),
			patch.object(dashboard, "get_lots", return_value=[LOT]),
			patch.object(dashboard, "get_linked_lots", return_value=LINKED),
			patch.object(dashboard, "get_purchase_orders", return_value=PURCHASE_ORDERS),
			patch.object(dashboard, "get_lots_with_work_orders", return_value={"L-1"}),
			patch.object(dashboard, "get_sewing_processes", return_value=[]),
			patch.object(dashboard, "LotMetrics", return_value=MagicMock(get_summary=lambda name: SUMMARY)),
			patch.object(dashboard, "get_ppo_details", return_value=PPOS),
			patch.object(dashboard, "get_product_categories", return_value={"ITEM-V": "Vest"}),
		):
			return dashboard.get_dashboard_data()["lots"]

	def test_open_ppo_without_any_lot_is_a_lot_not_linked_row(self):
		rows = self.get_rows()
		self.assertEqual([row["lot"] for row in rows], ["L-1", None, None, None])
		row = next(row for row in rows if row["ppo"] == "PPO-2")
		self.assertEqual(row["ppo"], "PPO-2")
		self.assertEqual(row["status"], ladder.LOT_NOT_LINKED)
		self.assertEqual(row["item"], "ITEM-V")
		self.assertIsNone(row["ppo_qty"])
		self.assertEqual(row["delivery"], "2026-10-15")
		self.assertEqual(row["product_category"], "Vest")
		self.assertFalse(row["has_work_order"])
		self.assertEqual(row["purchase_orders"], [])

	def test_open_ppo_without_lot_but_with_purchase_orders_is_its_own_status(self):
		row = next(row for row in self.get_rows() if row["ppo"] == "PPO-4")
		self.assertEqual(row["status"], ladder.LOT_NOT_LINKED_PO_CREATED)
		self.assertIsNone(row["lot"])
		self.assertEqual([order["name"] for order in row["purchase_orders"]], ["PO-1", "PO-2"])
		self.assertEqual(row["posting_date"], "2026-10-31")
		self.assertEqual(row["ppo_qty"], 7)
		rank = ladder.get_status_rank
		self.assertLess(rank(ladder.LOT_NOT_LINKED, 0), row["status_rank"])
		self.assertLess(row["status_rank"], rank(ladder.LOTS_CLOSED, 0))

	def test_lot_not_linked_ranks_before_po_created(self):
		rank = ladder.get_status_rank
		self.assertLess(rank(ladder.LOT_NOT_LINKED, 0), rank(ladder.PO_CREATED, 0))
		self.assertEqual(self.get_rows()[1]["status_rank"], rank(ladder.LOT_NOT_LINKED, 0))

	def test_open_ppo_whose_lots_are_all_closed_is_a_lots_closed_row(self):
		row = next(row for row in self.get_rows() if row["ppo"] == "PPO-3")
		self.assertEqual(row["status"], ladder.LOTS_CLOSED)
		self.assertIsNone(row["lot"])
		self.assertEqual(row["closed_lots"], "L-3/1 (Closed), L-3/2 (Close)")
		self.assertEqual(row["ppo_qty"], 5)
		self.assertEqual(row["delivery"], "2026-10-20")
		self.assertFalse(row["has_work_order"])

	def test_lots_closed_row_sums_quantities_from_its_closed_lots(self):
		closed_lots = [
			{"name": "L-3/1", "production_order": "PPO-3", "item": "ITEM-C", "packing_combo": 5, "total_order_quantity": 200, "total_quantity": 40},
			{"name": "L-3/2", "production_order": "PPO-3", "item": "ITEM-C", "packing_combo": 5, "total_order_quantity": 250, "total_quantity": 50},
		]
		summaries = {
			"L-3/1": {**SUMMARY, "qty": 200, "cut": 200, "stitch": 190, "packed": 180, "dispatch": 180},
			"L-3/2": {**SUMMARY, "qty": 250, "cut": 240, "stitch": 240, "packed": 230, "dispatch": 220},
		}
		metrics = MagicMock(
			get_lot_quantity=lambda name: summaries[name]["qty"],
			get_summary=lambda name: summaries[name],
		)
		orders = [{"name": "PPO-3", "delivery_date": "2026-10-20", "posting_date": "2026-10-01"}]
		ppos = {"PPO-3": {"delivery": "2026-10-20", "item": "ITEM-C", "item_name": "C", "boxes": 90, "pieces": None, "lot_shares": {}}}
		with (
			patch.object(dashboard, "get_lots_by_names", return_value=closed_lots),
			patch.object(dashboard, "get_lots_with_work_orders", return_value={"L-3/1", "L-3/2"}),
			patch.object(dashboard, "LotMetrics", return_value=metrics),
			patch.object(dashboard, "get_ordered_boxes", return_value={}),
		):
			result = dashboard.get_closed_ppo_quantities(orders, {"PPO-3": {"L-3/1": "Closed", "L-3/2": "Closed"}}, ppos)
		self.assertEqual(
			result["PPO-3"],
			{
				"qty": 450.0,
				"is_set": False,
				"ppo_qty": 450.0,
				"planned": 0.0,
				"cut": 440.0,
				"stitch": 430.0,
				"packed": 410.0,
				"total": 0.0,
				"dispatch": 400.0,
				"to_alternative": 0.0,
				"balance": 50.0,
			},
		)

	def test_lots_closed_ranks_between_lot_not_linked_and_po_created(self):
		rank = ladder.get_status_rank
		self.assertLess(rank(ladder.LOT_NOT_LINKED, 0), rank(ladder.LOTS_CLOSED, 0))
		self.assertLess(rank(ladder.LOTS_CLOSED, 0), rank(ladder.PO_CREATED, 0))

	def test_ppo_with_an_open_lot_gets_only_its_lot_row(self):
		self.assertEqual([row["lot"] for row in self.get_rows() if row["ppo"] == "PPO-1"], ["L-1"])


class TestPurchaseOrders(TestCase):
	def test_purchase_orders_by_ppo_skip_cancelled_and_unreadable(self):
		rows = [
			{"parent": "PO-1", "production_order": "PPO-4"},
			{"parent": "PO-2", "production_order": "PPO-4"},
			{"parent": "PO-1", "production_order": "PPO-5"},
			{"parent": "PO-9", "production_order": "PPO-4"},
		]
		readable = [
			{"name": "PO-1", "status": "To Receive", "docstatus": 1},
			{"name": "PO-2", "status": "Draft", "docstatus": 0},
		]
		with (
			patch.object(production_orders.frappe, "get_all", return_value=rows) as get_all,
			patch.object(production_orders.frappe, "get_list", return_value=readable) as get_list,
		):
			result = production_orders.get_purchase_orders(["PPO-4", "PPO-5"])
		self.assertEqual(
			result,
			{
				"PPO-4": [{"name": "PO-1", "status": "To Receive"}, {"name": "PO-2", "status": "Draft"}],
				"PPO-5": [{"name": "PO-1", "status": "To Receive"}],
			},
		)
		self.assertEqual(get_all.call_args.args[0], "SD YRP Purchase Order Production Order")
		self.assertEqual(get_list.call_args.kwargs["filters"]["docstatus"], ["!=", 2])

	def test_no_ppos_no_query(self):
		with patch.object(production_orders.frappe, "get_all") as get_all:
			self.assertEqual(production_orders.get_purchase_orders([]), {})
		get_all.assert_not_called()

	def test_purchase_order_details_returns_supplier_dates_and_items(self):
		headers = [
			{
				"name": "PO-1",
				"status": "To Receive",
				"supplier": "SUP-1",
				"supplier_name": "Fabric Supplier-1",
				"transaction_date": "2026-12-14",
				"schedule_date": "2026-12-24",
			}
		]
		items = [
			{
				"parent": "PO-1",
				"item_code": "YARN-40S",
				"item_name": "Combed Cotton Yarn 40s",
				"qty": 100,
				"received_qty": 40,
				"cancelled_quantity": 10,
				"uom": "Kg",
				"schedule_date": "2026-12-24",
			}
		]
		with (
			patch.object(production_orders.frappe, "has_permission", return_value=True),
			patch.object(production_orders.frappe, "get_list", return_value=headers),
			patch.object(production_orders.frappe, "get_all", return_value=items),
		):
			details = production_orders.get_purchase_order_details(["PO-1"])
		self.assertEqual(
			details["PO-1"],
			{
				"name": "PO-1",
				"status": "To Receive",
				"supplier": "Fabric Supplier-1",
				"transaction_date": "2026-12-14",
				"delivery_date": "2026-12-24",
				"items": [
					{
						"item_code": "YARN-40S",
						"item_name": "Combed Cotton Yarn 40s",
						"qty": 90.0,
						"received_qty": 40.0,
						"uom": "Kg",
						"delivery_date": "2026-12-24",
					}
				],
			},
		)


class TestLinkedLots(TestCase):
	def test_any_lot_status_and_ordered_detail_rows_count_as_linked(self):
		calls = []

		def get_all(doctype, filters, fields, distinct=False, limit_page_length=None):
			calls.append((doctype, filters))
			if doctype == "YRP Production Ordered Detail":
				return [{"parent": "PPO-2", "lot": "L-2"}]
			if "name" in filters:
				return [{"name": "L-2", "status": "Closed", "production_order": "PPO-9"}]
			return [{"name": "L-1", "status": "Closed", "production_order": "PPO-1"}]

		with patch.object(production_orders.frappe, "get_all", side_effect=get_all):
			linked = production_orders.get_linked_lots(["PPO-1", "PPO-2", "PPO-3"])
		self.assertEqual(linked, {"PPO-1": {"L-1": "Closed"}, "PPO-2": {"L-2": "Closed"}})
		self.assertNotIn("status", calls[0][1])
		self.assertEqual(calls[1][1]["parenttype"], production_orders.PPO)


class TestPpoTimeAndActionSummary(TestCase):
	def setUp(self):
		tas = [
			(f"{TA_PREFIX}TA-1", "YRP Production Order", f"{TA_PREFIX}PPO-ONTIME", 0, "In Progress", "2027-02-02"),
			(f"{TA_PREFIX}TA-2", "YRP Production Order", f"{TA_PREFIX}PPO-DELAYED", 0, "In Progress", "2027-02-20"),
			(f"{TA_PREFIX}TA-3", "YRP Production Order", f"{TA_PREFIX}PPO-NO-DONE", 0, "In Progress", "2027-02-10"),
			(f"{TA_PREFIX}TA-4", "YRP Production Order", f"{TA_PREFIX}PPO-CANCELLED", 2, "In Progress", "2027-02-01"),
			(f"{TA_PREFIX}TA-5", "YRP Production Order", f"{TA_PREFIX}PPO-CLOSED", 0, "Completed", "2027-01-15"),
		]
		for name, against, against_id, docstatus, status, end_date in tas:
			frappe.db.sql(
				"""insert into `tabSD YRP Time and Action`
				(name, against, against_id, docstatus, status, end_date)
				values (%s, %s, %s, %s, %s, %s)""",
				(name, against, against_id, docstatus, status, end_date),
			)
		details = [
			(f"{TA_PREFIX}D-1", f"{TA_PREFIX}TA-1", 1, "FABRIC PO RELESING", "2026-12-10", "2026-12-12"),
			(f"{TA_PREFIX}D-2", f"{TA_PREFIX}TA-1", 2, "FILE RECEIPT", "2026-12-15", "2026-12-16"),
			(f"{TA_PREFIX}D-3", f"{TA_PREFIX}TA-1", 3, "DISPATCH", "2027-02-02", None),
			(f"{TA_PREFIX}D-4", f"{TA_PREFIX}TA-2", 1, "FABRIC PO RELESING", "2026-12-07", "2026-12-15"),
			(f"{TA_PREFIX}D-5", f"{TA_PREFIX}TA-2", 2, "DISPATCH", "2027-02-20", None),
			(f"{TA_PREFIX}D-6", f"{TA_PREFIX}TA-3", 1, "FABRIC PO RELESING", "2026-12-22", None),
			(f"{TA_PREFIX}D-7", f"{TA_PREFIX}TA-5", 1, "DISPATCH", "2027-01-15", "2027-01-14"),
		]
		for name, parent, idx, action, rescheduled, actual in details:
			frappe.db.sql(
				"""insert into `tabSD YRP Time and Action Detail`
				(name, parent, parenttype, parentfield, idx, action, rescheduled_date, actual_date)
				values (%s, %s, 'SD YRP Time and Action', 'details', %s, %s, %s, %s)""",
				(name, parent, idx, action, rescheduled, actual),
			)

	def tearDown(self):
		frappe.db.rollback()

	def test_summaries_pick_last_completed_action_and_skip_cancelled(self):
		summaries = production_orders.get_ppo_time_and_action_summaries(
			[
				f"{TA_PREFIX}PPO-ONTIME",
				f"{TA_PREFIX}PPO-DELAYED",
				f"{TA_PREFIX}PPO-NO-DONE",
				f"{TA_PREFIX}PPO-CANCELLED",
				f"{TA_PREFIX}PPO-NONE",
				f"{TA_PREFIX}PPO-CLOSED",
			]
		)
		self.assertEqual(
			summaries[f"{TA_PREFIX}PPO-ONTIME"],
			{
				"name": f"{TA_PREFIX}TA-1",
				"status": "In Progress",
				"expected_delivery": "2027-02-02",
				"expected_action": "DISPATCH",
				"last_action": "FILE RECEIPT",
				"last_rescheduled_date": "2026-12-15",
				"last_actual_date": "2026-12-16",
			},
		)
		self.assertEqual(summaries[f"{TA_PREFIX}PPO-NO-DONE"]["last_action"], None)
		self.assertEqual(summaries[f"{TA_PREFIX}PPO-NO-DONE"]["last_rescheduled_date"], None)
		self.assertEqual(summaries[f"{TA_PREFIX}PPO-NO-DONE"]["expected_delivery"], "2027-02-10")
		self.assertEqual(summaries[f"{TA_PREFIX}PPO-NO-DONE"]["expected_action"], "FABRIC PO RELESING")
		self.assertNotIn(f"{TA_PREFIX}PPO-CANCELLED", summaries)
		self.assertNotIn(f"{TA_PREFIX}PPO-NONE", summaries)
		self.assertEqual(summaries[f"{TA_PREFIX}PPO-CLOSED"]["last_action"], "DISPATCH")

	def test_empty_input_makes_no_query(self):
		with patch("frappe.db.sql") as sql:
			self.assertEqual(production_orders.get_ppo_time_and_action_summaries([]), {})
		sql.assert_not_called()

	def test_ta_status_compares_expected_delivery_with_ppo_delivery(self):
		self.assertEqual(dashboard.get_ta_status(None, "2027-02-15"), "T&A Not Created")
		self.assertEqual(
			dashboard.get_ta_status({"expected_delivery": "2027-02-02", "status": "In Progress"}, "2027-02-15"),
			"On Time",
		)
		self.assertEqual(
			dashboard.get_ta_status({"expected_delivery": "2027-02-15", "status": "In Progress"}, "2027-02-15"),
			"On Time",
		)
		self.assertEqual(
			dashboard.get_ta_status({"expected_delivery": "2027-02-20", "status": "In Progress"}, "2027-02-15"),
			"Delayed",
		)
		self.assertEqual(
			dashboard.get_ta_status({"expected_delivery": None, "status": "In Progress"}, "2027-02-15"),
			"In Progress",
		)

	def test_dashboard_data_attaches_ta_fields_to_all_three_ppo_only_statuses(self):
		ppo_names = [
			f"{TA_PREFIX}PPO-ONTIME",
			f"{TA_PREFIX}PPO-DELAYED",
			f"{TA_PREFIX}PPO-NONE",
			f"{TA_PREFIX}PPO-CLOSED",
		]
		orders = [{"name": name, "delivery_date": "2027-02-15", "posting_date": "2026-12-01"} for name in ppo_names]
		ppos = {
			name: {"delivery": "2027-02-15", "item": "ITEM-A", "item_name": "A", "boxes": 10, "pieces": None, "lot_shares": {}}
			for name in ppo_names
		}
		linked = {f"{TA_PREFIX}PPO-CLOSED": {"L-CLOSED": "Closed"}}
		purchase_orders = {f"{TA_PREFIX}PPO-DELAYED": [{"name": "PO-1", "status": "To Receive"}]}
		with (
			patch.object(dashboard.frappe, "get_list", return_value=orders),
			patch.object(dashboard, "get_lots", return_value=[]),
			patch.object(dashboard, "get_linked_lots", return_value=linked),
			patch.object(dashboard, "get_purchase_orders", return_value=purchase_orders),
			patch.object(dashboard, "get_lots_with_work_orders", return_value=set()),
			patch.object(dashboard, "get_sewing_processes", return_value=[]),
			patch.object(dashboard, "LotMetrics", return_value=MagicMock()),
			patch.object(dashboard, "get_ppo_details", return_value=ppos),
			patch.object(dashboard, "get_product_categories", return_value={}),
		):
			rows = {row["ppo"]: row for row in dashboard.get_dashboard_data()["lots"]}
		ontime = rows[f"{TA_PREFIX}PPO-ONTIME"]
		self.assertEqual(ontime["status"], ladder.LOT_NOT_LINKED)
		self.assertEqual(ontime["ta_status"], "On Time")
		self.assertEqual(ontime["ta_last_action"], "FILE RECEIPT")
		self.assertEqual(ontime["ta_last_rescheduled_date"], "2026-12-15")
		self.assertEqual(ontime["ta_last_actual_date"], "2026-12-16")
		self.assertEqual(ontime["ta_expected_delivery"], "2027-02-02")
		self.assertEqual(ontime["ta_expected_action"], "DISPATCH")

		delayed = rows[f"{TA_PREFIX}PPO-DELAYED"]
		self.assertEqual(delayed["status"], ladder.LOT_NOT_LINKED_PO_CREATED)
		self.assertEqual(delayed["ta_status"], "Delayed")
		self.assertEqual(delayed["ta_last_action"], "FABRIC PO RELESING")
		self.assertEqual(delayed["ta_last_rescheduled_date"], "2026-12-07")
		self.assertEqual(delayed["ta_expected_action"], "DISPATCH")

		none_row = rows[f"{TA_PREFIX}PPO-NONE"]
		self.assertEqual(none_row["ta_status"], "T&A Not Created")
		self.assertIsNone(none_row["ta_last_action"])
		self.assertIsNone(none_row["ta_last_rescheduled_date"])
		self.assertIsNone(none_row["ta_expected_action"])

		closed_row = rows[f"{TA_PREFIX}PPO-CLOSED"]
		self.assertEqual(closed_row["status"], ladder.LOTS_CLOSED)
		self.assertEqual(closed_row["ta_status"], "On Time")
		self.assertEqual(closed_row["ta_last_action"], "DISPATCH")
		self.assertEqual(closed_row["ta_last_rescheduled_date"], "2027-01-15")
		self.assertEqual(closed_row["ta_expected_action"], "DISPATCH")


class TestLatestLotDocuments(TestCase):
	def setUp(self):
		self.addCleanup(frappe.db.rollback)
		lot_a, lot_b = f"{TA_PREFIX}LOT-A", f"{TA_PREFIX}LOT-B"
		for name, lot, posting_date, posting_time, process, docstatus in [
			(f"{TA_PREFIX}DC-OLD", lot_a, "2026-12-10", "09:00:00", "Knitting", 1),
			(f"{TA_PREFIX}DC-NEW", lot_a, "2026-12-15", "11:00:00", "Dyeing", 1),
			(f"{TA_PREFIX}DC-DRAFT", lot_a, "2026-12-20", "12:00:00", "Cutting", 0),
			(f"{TA_PREFIX}DC-CAN", lot_b, "2026-12-18", "10:00:00", "Knitting", 2),
		]:
			frappe.db.sql(
				"""insert into `tabYRP Delivery Challan`
				(name, lot, posting_date, posting_time, process_name, docstatus)
				values (%s, %s, %s, %s, %s, %s)""",
				(name, lot, posting_date, posting_time, process, docstatus),
			)
		for name, lot, posting_date, posting_time, process, docstatus, is_return in [
			(f"{TA_PREFIX}GRN-OLD", lot_a, "2026-12-11", "09:00:00", "Knitting", 1, 0),
			(f"{TA_PREFIX}GRN-NEW", lot_a, "2026-12-16", "14:00:00", "Dyeing", 1, 0),
			(f"{TA_PREFIX}GRN-RET", lot_a, "2026-12-19", "15:00:00", "Dyeing", 1, 1),
			(f"{TA_PREFIX}GRN-DRAFT", lot_b, "2026-12-18", "10:00:00", "Knitting", 0, 0),
		]:
			frappe.db.sql(
				"""insert into `tabYRP Goods Received Note`
				(name, lot, posting_date, posting_time, process_name, docstatus, is_return)
				values (%s, %s, %s, %s, %s, %s, %s)""",
				(name, lot, posting_date, posting_time, process, docstatus, is_return),
			)

	def test_returns_latest_submitted_dc_and_non_return_grn_per_lot_and_process(self):
		lot_a, lot_b = f"{TA_PREFIX}LOT-A", f"{TA_PREFIX}LOT-B"
		frappe.db.sql(
			"""insert into `tabYRP Delivery Challan`
			(name, lot, posting_date, posting_time, process_name, docstatus)
			values (%s, %s, %s, %s, %s, 1)""",
			(f"{TA_PREFIX}DC-KNIT-OLDER", lot_a, "2026-12-08", "08:00:00", "Knitting"),
		)
		frappe.db.sql(
			"""insert into `tabYRP Goods Received Note`
			(name, lot, posting_date, posting_time, process_name, docstatus, is_return)
			values (%s, %s, %s, %s, %s, 1, 0)""",
			(f"{TA_PREFIX}GRN-KNIT-OLDER", lot_a, "2026-12-09", "08:00:00", "Knitting"),
		)
		dcs = production_orders.get_latest_delivery_challans_by_process([lot_a, lot_b])
		grns = production_orders.get_latest_goods_received_notes_by_process([lot_a, lot_b])
		self.assertNotIn(lot_b, dcs)
		self.assertNotIn(lot_b, grns)
		self.assertEqual(
			{proc: entry[1] for proc, entry in dcs[lot_a].items()},
			{
				"Knitting": {
					"name": f"{TA_PREFIX}DC-OLD",
					"posting_date": "2026-12-10",
					"posting_time": "09:00:00",
					"process_name": "Knitting",
				},
				"Dyeing": {
					"name": f"{TA_PREFIX}DC-NEW",
					"posting_date": "2026-12-15",
					"posting_time": "11:00:00",
					"process_name": "Dyeing",
				},
			},
		)
		self.assertEqual(
			{proc: entry[1] for proc, entry in grns[lot_a].items()},
			{
				"Knitting": {
					"name": f"{TA_PREFIX}GRN-OLD",
					"posting_date": "2026-12-11",
					"posting_time": "09:00:00",
					"process_name": "Knitting",
				},
				"Dyeing": {
					"name": f"{TA_PREFIX}GRN-NEW",
					"posting_date": "2026-12-16",
					"posting_time": "14:00:00",
					"process_name": "Dyeing",
				},
			},
		)
		# Dyeing is newer than Knitting, so pick_latest_stage_document across both returns Dyeing.
		self.assertEqual(
			dashboard.pick_latest_stage_document(dcs, lot_a, {"Knitting", "Dyeing"})["name"],
			f"{TA_PREFIX}DC-NEW",
		)
		self.assertEqual(
			dashboard.pick_latest_stage_document(grns, lot_a, {"Knitting", "Dyeing"})["name"],
			f"{TA_PREFIX}GRN-NEW",
		)

	def test_stage_picker_returns_only_current_stage_dc_and_grn_never_previous_stage(self):
		lot_a = f"{TA_PREFIX}LOT-A"
		dcs_by_proc = production_orders.get_latest_delivery_challans_by_process([lot_a])
		grns_by_proc = production_orders.get_latest_goods_received_notes_by_process([lot_a])
		# Knitting gets Knitting's DC/GRN, Dyeing gets Dyeing's DC/GRN, Washing gets None (not Dyeing's!)
		self.assertEqual(dashboard.pick_latest_stage_document(dcs_by_proc, lot_a, {"Knitting"})["name"], f"{TA_PREFIX}DC-OLD")
		self.assertEqual(dashboard.pick_latest_stage_document(dcs_by_proc, lot_a, {"Dyeing"})["name"], f"{TA_PREFIX}DC-NEW")
		self.assertIsNone(dashboard.pick_latest_stage_document(dcs_by_proc, lot_a, {"Washing"}))
		self.assertEqual(dashboard.pick_latest_stage_document(grns_by_proc, lot_a, {"Knitting"})["name"], f"{TA_PREFIX}GRN-OLD")
		self.assertEqual(dashboard.pick_latest_stage_document(grns_by_proc, lot_a, {"Dyeing"})["name"], f"{TA_PREFIX}GRN-NEW")
		self.assertIsNone(dashboard.pick_latest_stage_document(grns_by_proc, lot_a, {"Washing"}))

	def test_lot_ta_summaries_attach_to_lot_rows(self):
		lot_a = f"{TA_PREFIX}LOT-A"
		frappe.db.sql(
			"""insert into `tabSD YRP Time and Action`
			(name, against, against_id, docstatus, status, end_date)
			values (%s, 'SD YRP Lot', %s, 0, 'In Progress', '2027-02-10')""",
			(f"{TA_PREFIX}TA-LOTA", lot_a),
		)
		frappe.db.sql(
			"""insert into `tabSD YRP Time and Action Detail`
			(name, parent, parenttype, parentfield, idx, action, rescheduled_date, actual_date)
			values (%s, %s, 'SD YRP Time and Action', 'details', 1, 'KNITTING', '2026-12-10', '2026-12-11')""",
			(f"{TA_PREFIX}TA-LOTA-D1", f"{TA_PREFIX}TA-LOTA"),
		)
		summaries = production_orders.get_time_and_action_summaries(production_orders.LOT, [lot_a])
		self.assertEqual(summaries[lot_a]["last_action"], "KNITTING")
		self.assertEqual(summaries[lot_a]["last_rescheduled_date"], "2026-12-10")
		self.assertEqual(summaries[lot_a]["expected_delivery"], "2027-02-10")

	def test_dc_and_grn_details_return_supplier_reference_and_items(self):
		dc_name, grn_name = f"{TA_PREFIX}DC-NEW", f"{TA_PREFIX}GRN-NEW"
		frappe.db.sql(
			"""update `tabYRP Delivery Challan`
			set work_order='WO-1', supplier='Dyeing-1', supplier_name='Dyeing-1', total_delivered_qty=56
			where name=%s""",
			(dc_name,),
		)
		frappe.db.sql(
			"""insert into `tabYRP Delivery Challan Item`
			(name, parent, parenttype, parentfield, idx, item_variant, delivered_quantity, qty, uom)
			values (%s, %s, 'YRP Delivery Challan', 'items', 1, 'Jersey Fabric-20-Plain', 56, 56, 'Kg')""",
			(f"{TA_PREFIX}DCI-1", dc_name),
		)
		frappe.db.sql(
			"""update `tabYRP Goods Received Note`
			set against='YRP Work Order', against_id='WO-1', supplier='Dyeing-1', supplier_name='Dyeing-1',
				supplier_document_no='SDOC-WO-1', total_received_quantity=54
			where name=%s""",
			(grn_name,),
		)
		frappe.db.sql(
			"""insert into `tabYRP Goods Received Note Item`
			(name, parent, parenttype, parentfield, idx, item_variant, quantity, uom)
			values (%s, %s, 'YRP Goods Received Note', 'items', 1, 'Jersey Fabric-20-White', 54, 'Kg')""",
			(f"{TA_PREFIX}GRNI-1", grn_name),
		)
		dc_details = production_orders.get_delivery_challan_details([dc_name])
		grn_details = production_orders.get_goods_received_note_details([grn_name])
		self.assertEqual(dc_details[dc_name]["work_order"], "WO-1")
		self.assertEqual(dc_details[dc_name]["supplier"], "Dyeing-1")
		self.assertEqual(dc_details[dc_name]["total_qty"], 56.0)
		self.assertEqual(dc_details[dc_name]["items"], [{"item": "Jersey Fabric-20-Plain", "qty": 56.0, "uom": "Kg"}])
		self.assertEqual(grn_details[grn_name]["against_id"], "WO-1")
		self.assertEqual(grn_details[grn_name]["supplier_document_no"], "SDOC-WO-1")
		self.assertEqual(grn_details[grn_name]["total_qty"], 54.0)
		self.assertEqual(grn_details[grn_name]["items"], [{"item": "Jersey Fabric-20-White", "qty": 54.0, "uom": "Kg"}])

	def test_empty_or_unpermitted_makes_no_query(self):
		with patch.object(production_orders.frappe.db, "sql") as sql:
			self.assertEqual(production_orders.get_latest_delivery_challans_by_process([]), {})
			self.assertEqual(production_orders.get_latest_goods_received_notes_by_process([]), {})
		sql.assert_not_called()
		with (
			patch.object(production_orders.frappe, "has_permission", return_value=False),
			patch.object(production_orders.frappe.db, "sql") as sql,
		):
			self.assertEqual(production_orders.get_latest_delivery_challans_by_process(["L-1"]), {})
			self.assertEqual(production_orders.get_latest_goods_received_notes_by_process(["L-1"]), {})
		sql.assert_not_called()

	def test_rework_dcs_and_grns_are_excluded_from_latest_stage_documents(self):
		lot_a = f"{TA_PREFIX}LOT-A"
		frappe.db.sql(
			"""insert into `tabYRP Delivery Challan`
			(name, lot, posting_date, posting_time, process_name, docstatus, is_rework)
			values (%s, %s, '2026-12-25', '18:00:00', 'Dyeing', 1, 1)""",
			(f"{TA_PREFIX}DC-REWORK", lot_a),
		)
		frappe.db.sql(
			"""insert into `tabYRP Goods Received Note`
			(name, lot, posting_date, posting_time, process_name, docstatus, is_return, is_rework)
			values (%s, %s, '2026-12-25', '18:00:00', 'Dyeing', 1, 0, 1)""",
			(f"{TA_PREFIX}GRN-REWORK", lot_a),
		)
		dcs = production_orders.get_latest_delivery_challans_by_process([lot_a])
		grns = production_orders.get_latest_goods_received_notes_by_process([lot_a])
		self.assertEqual(dcs[lot_a]["Dyeing"][1]["name"], f"{TA_PREFIX}DC-NEW")
		self.assertEqual(grns[lot_a]["Dyeing"][1]["name"], f"{TA_PREFIX}GRN-NEW")

	def test_multi_lot_po_grns_are_resolved_and_non_qualifying_pos_are_excluded(self):
		lot_a, lot_b = f"{TA_PREFIX}LOT-A", f"{TA_PREFIX}LOT-B"
		# Multi-lot PO GRN has parent lot=NULL and child item rows for lot_a and lot_b
		frappe.db.sql(
			"""insert into `tabYRP Goods Received Note`
			(name, lot, against, against_id, posting_date, posting_time, process_name, docstatus, is_return)
			values (%s, NULL, 'Purchase Order', 'PO-YARN-1', '2026-12-20', '10:00:00', NULL, 1, 0)""",
			(f"{TA_PREFIX}GRN-PO-MULTI",),
		)
		frappe.db.sql(
			"""insert into `tabYRP Goods Received Note Item`
			(name, parent, parenttype, parentfield, idx, lot, item_variant, quantity)
			values
				(%s, %s, 'YRP Goods Received Note', 'items', 1, %s, 'Yarn-40s', 50),
				(%s, %s, 'YRP Goods Received Note', 'items', 2, %s, 'Yarn-40s', 60)""",
			(f"{TA_PREFIX}GRNI-M1", f"{TA_PREFIX}GRN-PO-MULTI", lot_a, f"{TA_PREFIX}GRNI-M2", f"{TA_PREFIX}GRN-PO-MULTI", lot_b),
		)
		# Newer trims/accessory PO GRN must NOT override qualifying yarn/fabric PO GRN
		frappe.db.sql(
			"""insert into `tabYRP Goods Received Note`
			(name, lot, against, against_id, posting_date, posting_time, process_name, docstatus, is_return)
			values (%s, %s, 'Purchase Order', 'PO-TRIMS-1', '2026-12-22', '12:00:00', NULL, 1, 0)""",
			(f"{TA_PREFIX}GRN-PO-TRIMS", lot_a),
		)
		result = production_orders.get_latest_purchase_order_grns(
			[lot_a, lot_b],
			qualifying_pos_by_lot={lot_a: {"PO-YARN-1"}, lot_b: {"PO-YARN-1"}},
		)
		self.assertEqual(result[lot_a]["name"], f"{TA_PREFIX}GRN-PO-MULTI")
		self.assertEqual(result[lot_a]["posting_date"], "2026-12-20")
		self.assertEqual(result[lot_b]["name"], f"{TA_PREFIX}GRN-PO-MULTI")
		# Lot without any qualifying yarn/fabric PO must not pick up trims PO GRN
		no_yarn = production_orders.get_latest_purchase_order_grns([lot_a], qualifying_pos_by_lot={})
		self.assertNotIn(lot_a, no_yarn)

	def test_unlinked_ppo_converts_boxes_to_pieces_from_fg_master_or_approved_ipd_not_ratio(self):
		# FG Item Master takes precedence; otherwise single approved IPD packing_combo is used (ignoring unapproved IPDs).
		def fake_get_all(doctype, filters=None, fields=None, **kwargs):
			if doctype == "SD YRP FG Item Master":
				if "name" in (filters or {}):
					return [{"name": "VEST-FG", "item": "VEST-FG", "pcs_per_box": 12}]
				return []
			if doctype == "YRP Item Production Detail":
				return [
					{"item": "VEST-IPD", "packing_combo": 5, "approval_status": "Approved"},
					{"item": "VEST-IPD", "packing_combo": 10, "approval_status": "Draft"},
					{"item": "VEST-DRAFT", "packing_combo": 10, "approval_status": "Not Approved"},
					{"item": "VEST-AMBIG", "packing_combo": 5, "approval_status": "Approved"},
					{"item": "VEST-AMBIG", "packing_combo": 12, "approval_status": "Approved"},
				]
			return []

		with (
			patch.object(production_orders.frappe.db, "exists", return_value=True),
			patch.object(production_orders.frappe.db, "has_column", return_value=True),
			patch.object(production_orders.frappe, "get_all", side_effect=fake_get_all),
		):
			ppb = production_orders.get_item_pieces_per_box(["VEST-FG", "VEST-IPD", "VEST-DRAFT", "VEST-AMBIG"])
		self.assertEqual(ppb["VEST-FG"], (12.0, "fg item master"))
		self.assertEqual(ppb["VEST-IPD"], (5.0, "packing combo"))
		self.assertNotIn("VEST-DRAFT", ppb)
		self.assertNotIn("VEST-AMBIG", ppb)

		# get_unlinked_ppo_pieces converts only truly unlinked PPOs with precedence:
		# FG Item Master -> explicit PPO production_detail -> single approved IPD packing_combo.
		unlinked_orders = [
			{"name": "PPO-U1", "delivery_date": "2027-02-01", "posting_date": "2026-12-01"},
			{
				"name": "PPO-U2",
				"delivery_date": "2027-02-01",
				"posting_date": "2026-12-01",
				"production_detail": "IPD-EXPLICIT",
			},
			{
				"name": "PPO-U3",
				"delivery_date": "2027-02-01",
				"posting_date": "2026-12-01",
				"production_detail": "IPD-EXPLICIT",
			},
		]
		ppos = {
			"PPO-U1": {
				"delivery": "2027-02-01",
				"item": "VEST-IPD",
				"item_name": "Vest IPD",
				"boxes": 50.0,
				"pieces": None,
				"lot_shares": {},
			},
			"PPO-U2": {
				"delivery": "2027-02-01",
				"item": "VEST-FG",
				"item_name": "Vest FG",
				"boxes": 10.0,
				"pieces": None,
				"lot_shares": {},
			},
			"PPO-U3": {
				"delivery": "2027-02-01",
				"item": "VEST-AMBIG",
				"item_name": "Vest Ambig",
				"boxes": 10.0,
				"pieces": None,
				"lot_shares": {},
			},
		}
		with (
			patch.object(
				dashboard,
				"get_item_pieces_per_box",
				return_value={
					"VEST-IPD": (5.0, "packing combo"),
					"VEST-FG": (12.0, "fg item master"),
				},
			),
			patch.object(dashboard.frappe.db, "has_column", return_value=True),
			patch.object(
				dashboard.frappe,
				"get_all",
				return_value=[{"name": "IPD-EXPLICIT", "packing_combo": 10, "approval_status": "Approved"}],
			),
		):
			converted = dashboard.get_unlinked_ppo_pieces(unlinked_orders, ppos)
		self.assertEqual(converted["PPO-U1"], (250.0, 5.0, "packing combo"))
		# FG Item Master (12) beats explicit production_detail (10)
		self.assertEqual(converted["PPO-U2"], (120.0, 12.0, "fg item master"))
		# Explicit production_detail (10) resolves when FG Item Master is absent
		self.assertEqual(converted["PPO-U3"], (100.0, 10.0, "packing combo"))

	def test_unlinked_ppo_ignores_unapproved_explicit_production_detail(self):
		unlinked_orders = [
			{
				"name": "PPO-FALLBACK",
				"delivery_date": "2027-02-01",
				"posting_date": "2026-12-01",
				"production_detail": "IPD-UNAPPROVED-1",
			},
			{
				"name": "PPO-NONE",
				"delivery_date": "2027-02-01",
				"posting_date": "2026-12-01",
				"production_detail": "IPD-UNAPPROVED-2",
			},
			{
				"name": "PPO-APPROVED",
				"delivery_date": "2027-02-01",
				"posting_date": "2026-12-01",
				"production_detail": "IPD-APPROVED",
			},
		]
		ppos = {
			"PPO-FALLBACK": {
				"delivery": "2027-02-01",
				"item": "VEST-IPD",
				"item_name": "Vest IPD",
				"boxes": 10.0,
				"pieces": None,
				"lot_shares": {},
			},
			"PPO-NONE": {
				"delivery": "2027-02-01",
				"item": "VEST-NO-APPROVED",
				"item_name": "Vest No Approved",
				"boxes": 10.0,
				"pieces": None,
				"lot_shares": {},
			},
			"PPO-APPROVED": {
				"delivery": "2027-02-01",
				"item": "VEST-NO-APPROVED",
				"item_name": "Vest No Approved",
				"boxes": 10.0,
				"pieces": None,
				"lot_shares": {},
			},
		}
		# Even if a stub ignores filters and returns unapproved rows, both the query filter and Python guard reject them.
		ipd_rows = [
			{"name": "IPD-UNAPPROVED-1", "packing_combo": 20, "approval_status": "Not Approved"},
			{"name": "IPD-UNAPPROVED-2", "packing_combo": 15, "approval_status": "Draft"},
			{"name": "IPD-APPROVED", "packing_combo": 8, "approval_status": "Approved"},
		]
		with (
			patch.object(
				dashboard,
				"get_item_pieces_per_box",
				return_value={"VEST-IPD": (5.0, "packing combo")},
			),
			patch.object(dashboard.frappe.db, "has_column", return_value=True),
			patch.object(dashboard.frappe, "get_all", return_value=ipd_rows) as get_all,
		):
			converted = dashboard.get_unlinked_ppo_pieces(unlinked_orders, ppos)
		self.assertEqual(get_all.call_args.kwargs["filters"]["approval_status"], "Approved")
		self.assertIn("approval_status", get_all.call_args.kwargs["fields"])
		# Falls back to the item's single approved IPD (5) instead of unapproved explicit IPD (20)
		self.assertEqual(converted["PPO-FALLBACK"], (50.0, 5.0, "packing combo"))
		# Unapproved explicit IPD with no fallback remains unconverted (None)
		self.assertNotIn("PPO-NONE", converted)
		# Approved explicit IPD is used
		self.assertEqual(converted["PPO-APPROVED"], (80.0, 8.0, "packing combo"))

	def test_one_piece_per_box_items_resolve_via_item_master_or_box_uom(self):
		def fake_get_all(doctype, filters=None, fields=None, **kwargs):
			if doctype == "SD YRP FG Item Master":
				if "name1" in (filters or {}):
					return [{"name": "UID-1", "item": None, "name1": "ITEM-FG-NAME1", "pcs_per_box": 1}]
				return []
			if doctype == "Item":
				return [{"name": "ITEM-CUSTOM-1", "custom_pieces_per_box": 1}]
			if doctype == "YRP Item Production Detail":
				return [{"item": "ITEM-IPD-1", "packing_combo": 1, "approval_status": "Approved"}]
			if doctype == "UOM Conversion Detail":
				return [{"parent": "ITEM-UOM-1", "conversion_factor": 1}]
			return []

		with (
			patch.object(production_orders.frappe.db, "exists", return_value=True),
			patch.object(production_orders.frappe.db, "has_column", return_value=True),
			patch.object(production_orders.frappe, "get_all", side_effect=fake_get_all),
		):
			ppb = production_orders.get_item_pieces_per_box(
				["ITEM-FG-NAME1", "ITEM-CUSTOM-1", "ITEM-IPD-1", "ITEM-UOM-1"]
			)
		self.assertEqual(ppb["ITEM-FG-NAME1"], (1.0, "fg item master"))
		self.assertEqual(ppb["ITEM-CUSTOM-1"], (1.0, "item master"))
		self.assertEqual(ppb["ITEM-IPD-1"], (1.0, "packing combo"))
		self.assertEqual(ppb["ITEM-UOM-1"], (1.0, "box uom"))

	def test_linked_lot_with_zero_combo_and_qty_uses_fallback_or_none_never_zero(self):
		orders = [
			{"name": "PPO-F1", "delivery_date": "2027-02-01", "production_detail": None},
			{"name": "PPO-F2", "delivery_date": "2027-02-01", "production_detail": None},
		]
		lots = [
			{
				"name": "LOT-F1",
				"production_order": "PPO-F1",
				"item": "ITEM-ONE",
				"production_detail": None,
				"packing_combo": 0,
				"total_quantity": 0,
				"total_order_quantity": 0,
			},
			{
				"name": "LOT-F2",
				"production_order": "PPO-F2",
				"item": "ITEM-UNKNOWN",
				"production_detail": None,
				"packing_combo": 0,
				"total_quantity": 0,
				"total_order_quantity": 0,
			},
		]
		ppo_items = {
			"PPO-F1": {"boxes": 120.0, "item": "ITEM-ONE", "item_name": "Item One"},
			"PPO-F2": {"boxes": 80.0, "item": "ITEM-UNKNOWN", "item_name": "Item Unknown"},
		}
		with (
			patch.object(production_orders, "get_ppo_items", return_value=ppo_items),
			patch.object(production_orders, "get_ordered_boxes", return_value={"PPO-F1": {}, "PPO-F2": {}}),
			patch.object(
				production_orders,
				"resolve_fallback_pieces_per_box",
				return_value={"PPO-F1": (1.0, "box uom")},
			),
		):
			details = production_orders.get_ppo_details(orders, lots, {"LOT-F1": 0.0, "LOT-F2": 0.0})
		# Resolved via fallback -> 120 pcs instead of 0 / 0
		self.assertEqual(details["PPO-F1"]["pieces"], 120.0)
		self.assertEqual(details["PPO-F1"]["lot_shares"], {"LOT-F1": 120.0})
		# Truly unknown pcs/box -> None share so UI shows boxes instead of 0 / 0
		self.assertIsNone(details["PPO-F2"]["pieces"])
		self.assertEqual(details["PPO-F2"]["lot_shares"], {"LOT-F2": None})

		metrics = MagicMock()
		metrics.get_summary.return_value = {
			"qty": 0.0,
			"is_set": False,
			"status": ladder.NO_WORK_ORDER,
			"status_rank": 0,
			"purchase_split": None,
			"purchase_orders": [],
		}
		row_unknown = dashboard.get_lot_row(lots[1], details["PPO-F2"], metrics, has_work_order=False)
		self.assertIsNone(row_unknown["ppo_qty"])
		self.assertIsNone(row_unknown["balance"])

	def test_ordered_boxes_ignores_legacy_blank_variant_summary_rows(self):
		# Lot A has both variant rows (80) and a legacy blank-variant summary row (80) -> must count 80, not 160.
		# Lot B has only a legacy blank-variant row (50) -> falls back to 50.
		sql_rows = [
			("PPO-X", "LOT-A", 1, 80),
			("PPO-X", "LOT-A", 0, 80),
			("PPO-X", "LOT-B", 0, 50),
		]
		with patch.object(production_orders.frappe.db, "sql", return_value=sql_rows):
			ordered = production_orders.get_ordered_boxes(["PPO-X"])
		self.assertEqual(ordered["PPO-X"], {"LOT-A": 80.0, "LOT-B": 50.0})

	def test_dashboard_data_attaches_ppo_location_to_lot_and_unlinked_rows(self):
		orders = [
			{"name": "PPO-LOC-1", "delivery_date": "2027-02-01", "posting_date": "2026-12-01", "location": "Tiruppur"},
			{"name": "PPO-LOC-2", "delivery_date": "2027-02-01", "posting_date": "2026-12-01", "location": "Chengapalli"},
		]
		lots = [
			{
				"name": "LOT-LOC-1",
				"production_order": "PPO-LOC-1",
				"item": "ITEM-A",
				"production_detail": None,
				"season": None,
				"packing_combo": 5,
				"total_order_quantity": 250,
				"total_quantity": 50,
			}
		]
		ppos = {
			"PPO-LOC-1": {"delivery": "2027-02-01", "location": "Tiruppur", "item": "ITEM-A", "item_name": "A", "boxes": 50, "pieces": 250, "lot_shares": {"LOT-LOC-1": 250}},
			"PPO-LOC-2": {"delivery": "2027-02-01", "location": "Chengapalli", "item": "ITEM-B", "item_name": "B", "boxes": 20, "pieces": 100, "lot_shares": {}},
		}
		metrics = MagicMock()
		metrics.get_lot_quantity.return_value = 250.0
		metrics.get_summary.return_value = {
			"qty": 250.0,
			"is_set": False,
			"status": ladder.NO_WORK_ORDER,
			"status_rank": 0,
			"purchase_split": None,
			"purchase_orders": [],
		}
		with (
			patch.object(dashboard.frappe, "get_list", return_value=orders),
			patch.object(dashboard, "get_lots", return_value=lots),
			patch.object(dashboard, "get_linked_lots", return_value={}),
			patch.object(dashboard, "get_purchase_orders", return_value={}),
			patch.object(dashboard, "get_lots_with_work_orders", return_value=set()),
			patch.object(dashboard, "get_latest_delivery_challans_by_process", return_value={}),
			patch.object(dashboard, "get_latest_goods_received_notes_by_process", return_value={}),
			patch.object(dashboard, "get_latest_purchase_order_grns", return_value={}),
			patch.object(dashboard, "get_sewing_processes", return_value=[]),
			patch.object(dashboard, "LotMetrics", return_value=metrics),
			patch.object(dashboard, "get_ppo_details", return_value=ppos),
			patch.object(dashboard, "get_time_and_action_summaries", return_value={}),
			patch.object(dashboard, "get_ppo_time_and_action_summaries", return_value={}),
			patch.object(dashboard, "get_product_categories", return_value={}),
		):
			result = dashboard.get_dashboard_data()
		by_ppo = {row["ppo"]: row for row in result["lots"]}
		self.assertEqual(by_ppo["PPO-LOC-1"]["location"], "Tiruppur")
		self.assertEqual(by_ppo["PPO-LOC-2"]["location"], "Chengapalli")


class TestCuttingPlanDates(TestCase):
	def setUp(self):
		self.addCleanup(frappe.db.rollback)
		lot_a, lot_b = f"{TA_PREFIX}CP-LOT-A", f"{TA_PREFIX}CP-LOT-B"
		for name, lot, docstatus, cp_status, start_date, end_date in [
			(f"{TA_PREFIX}CP-1", lot_a, 1, "Cutting In Progress", "2026-12-10", "2026-12-14"),
			(f"{TA_PREFIX}CP-2", lot_a, 1, "Completed", "2026-12-08", "2026-12-18"),
			# Cancelled cp_status and non-submitted docstatus must be excluded
			(f"{TA_PREFIX}CP-CAN", lot_a, 1, "Cancelled", "2026-12-01", "2026-12-30"),
			(f"{TA_PREFIX}CP-DRAFT", lot_a, 0, "Planned", "2026-12-02", "2026-12-29"),
			(f"{TA_PREFIX}CP-DOC2", lot_b, 2, "Completed", "2026-12-05", "2026-12-20"),
		]:
			frappe.db.sql(
				"""insert into `tabSD YRP Cutting Plan`
				(name, lot, docstatus, cp_status, cutting_start_date, cutting_end_date)
				values (%s, %s, %s, %s, %s, %s)""",
				(name, lot, docstatus, cp_status, start_date, end_date),
			)

	def test_lot_metrics_exposes_cutting_dates_only_when_include_dashboard_is_true(self):
		lot_a, lot_b = f"{TA_PREFIX}CP-LOT-A", f"{TA_PREFIX}CP-LOT-B"
		lots = [
			{"name": lot_a, "item": "ITEM-A", "total_order_quantity": 100},
			{"name": lot_b, "item": "ITEM-B", "total_order_quantity": 100},
		]
		non_dash = dashboard.LotMetrics(lots, sewing_processes=[], include_dashboard=False)
		summary_off = non_dash.get_summary(lot_a)
		self.assertNotIn("cutting_start_date", summary_off)
		self.assertNotIn("cutting_end_date", summary_off)

		dash_metrics = dashboard.LotMetrics(lots, sewing_processes=[], include_dashboard=True)
		summary_a = dash_metrics.get_summary(lot_a)
		summary_b = dash_metrics.get_summary(lot_b)
		self.assertEqual(summary_a["cutting_start_date"], "2026-12-08")
		self.assertEqual(summary_a["cutting_end_date"], "2026-12-18")
		self.assertIsNone(summary_b["cutting_start_date"])
		self.assertIsNone(summary_b["cutting_end_date"])

		# Lot row carries dates from summary; PPO-only row sets both to None
		lot_row = dashboard.get_lot_row(
			{**LOT, "name": lot_a},
			PPOS["PPO-1"],
			dash_metrics,
			has_work_order=True,
			summary=summary_a,
		)
		self.assertEqual(lot_row["cutting_start_date"], "2026-12-08")
		self.assertEqual(lot_row["cutting_end_date"], "2026-12-18")
		ppo_row = dashboard.get_ppo_only_row(
			{"name": "PPO-2", "posting_date": "2026-12-01"},
			PPOS["PPO-2"],
			ladder.LOT_NOT_LINKED,
		)
		self.assertIsNone(ppo_row["cutting_start_date"])
		self.assertIsNone(ppo_row["cutting_end_date"])
