from unittest.mock import MagicMock, patch

import frappe
from frappe.utils import flt

from essdee_yrp.finishing_allocation import web as finishing_web
from essdee_yrp.finishing_allocation.test_allocation import UNITS, make_allocation
from essdee_yrp.planning.dashboard import dashboard
from essdee_yrp.planning.ta_conversion import convert_existing_ppo_tas
from essdee_yrp.time_and_action.create import create_time_and_action, get_sizes
from essdee_yrp.time_and_action.production_order import convert_to_lot_time_and_action
from essdee_yrp.time_and_action.sheet import get_time_and_action_sheet
from essdee_yrp.time_and_action.test_create import submitted_production_order
from essdee_yrp.time_and_action.test_rules import DEPENDENCIES, STEPS, save_actuals, set_window
from essdee_yrp.time_and_action.test_sync import dated_rows, sized_ipd
from essdee_yrp.time_and_action.testing import (
	TimeAndActionTestCase,
	make_lot,
	make_master,
	use_company_holidays,
)
from essdee_yrp.time_and_action.update import find_time_and_action, get_update_data
from essdee_yrp.time_and_action.web import get_lot_time_and_action

TIME_AND_ACTION = "SD YRP Time and Action"
LOT = "SD YRP Lot"
PRODUCTION_ORDER = "YRP Production Order"
START = "2026-11-02"


def add_lot_order_qty(lot: str, *quantities: float) -> None:
	for quantity in quantities:
		frappe.get_doc(
			{
				"doctype": "SD YRP Lot Order Detail",
				"parent": lot,
				"parenttype": LOT,
				"parentfield": "lot_order_details",
				"quantity": quantity,
			}
		).db_insert()


def save_lot(lot: str, **values):
	"""Save `lot` through its real controller + doc_events hooks."""
	doc = frappe.get_doc(LOT, lot)
	doc.update(values)
	doc.flags.ignore_mandatory = True
	doc.flags.ignore_links = True
	doc.save()
	return doc


def new_lot_doc(production_order=None, production_detail=None, item=None, quantities=()):
	"""Create a new SD YRP Lot through insert() so on_update fires."""
	doc = frappe.new_doc(LOT)
	doc.lot_name = f"TA-CONV-{frappe.generate_hash(length=6)}"
	doc.item = item or frappe.db.get_value(LOT, {"item": ["is", "set"]}, "item")
	doc.production_order = production_order
	doc.production_detail = production_detail
	doc.status = "Open"
	for quantity in quantities:
		doc.append("lot_order_details", {"quantity": quantity})
	doc.flags.ignore_mandatory = True
	doc.flags.ignore_links = True
	doc.insert()
	return doc


def make_ta_snapshot(ta_name: str) -> dict:
	doc = frappe.get_doc(TIME_AND_ACTION, ta_name)
	return {
		"master": doc.master,
		"start_date": str(doc.start_date),
		"end_date": str(doc.end_date),
		"status": doc.status,
		"description": doc.description,
		"details": [
			(row.action, str(row.date), str(row.rescheduled_date), str(row.actual_date or ""), row.reason)
			for row in doc.details
		],
		"dependent_details": [(row.action, row.dependent_action) for row in doc.dependent_details],
		"planned_suppliers": [(row.action, row.supplier) for row in doc.planned_suppliers],
	}


class TestPpoTaConversion(TimeAndActionTestCase):
	def setUp(self):
		use_company_holidays([], "2025-01-01", "2028-12-31")
		set_window(3650, 3650)
		self.master = make_master(STEPS, DEPENDENCIES)
		self.ipd = sized_ipd()
		self.ipd_item = frappe.db.get_value("YRP Item Production Detail", self.ipd, "item")

	def make_order_with_ta(self, planned_suppliers=None):
		order = submitted_production_order()
		ta = create_time_and_action(
			PRODUCTION_ORDER,
			order,
			self.master.name,
			START,
			planned_suppliers=planned_suppliers,
		)
		return order, ta

	def test_first_lot_linked_with_ipd_converts_ta_and_preserves_details(self):
		supplier = frappe.db.get_value("Supplier", {}, "name")
		order, ta = self.make_order_with_ta(planned_suppliers={STEPS[0][0]: [supplier]} if supplier else None)
		save_actuals(ta, {STEPS[0][0]: "2026-11-05"})
		frappe.db.set_value(TIME_AND_ACTION, ta, "description", "Keep this description")
		before = make_ta_snapshot(ta)

		lot = new_lot_doc(
			production_order=order,
			production_detail=self.ipd,
			item=self.ipd_item,
			quantities=(250, 150),
		)

		row = frappe.db.get_value(
			TIME_AND_ACTION, ta, ["against", "against_id", "item", "qty", "sizes"], as_dict=True
		)
		self.assertEqual(row.against, LOT)
		self.assertEqual(row.against_id, lot.name)
		self.assertEqual(row.item, self.ipd_item)
		self.assertEqual(flt(row.qty), 400.0)
		self.assertEqual(row.sizes, get_sizes(self.ipd))
		self.assertEqual(make_ta_snapshot(ta), before)

		# Converted T&A is valid, readable from Lot, /web update, /web sheet, and editable afterward.
		self.assertEqual(frappe.get_doc(LOT, lot.name).time_and_action, ta)
		self.assertEqual(find_time_and_action(LOT, lot.name), ta)
		self.assertEqual(get_lot_time_and_action(lot.name)["time_and_action"], ta)
		update_data = get_update_data(ta)
		self.assertEqual((update_data["against"], update_data["against_id"], flt(update_data["qty"])), (LOT, lot.name, 400.0))
		sheet_rows = {r["name"]: r for r in get_time_and_action_sheet(masters=[self.master.name])["rows"]}
		self.assertEqual((sheet_rows[ta]["against"], sheet_rows[ta]["lot"]), (LOT, lot.name))

		# Subsequent saves (actual date update) must pass validate_set_only_once and all T&A validations.
		save_actuals(ta, {STEPS[1][0]: "2026-11-06"})
		self.assertEqual(str(frappe.get_doc(TIME_AND_ACTION, ta).details[1].actual_date), "2026-11-06")

		# Idempotent when lot is saved again.
		save_lot(lot.name)
		self.assertEqual(frappe.db.get_value(TIME_AND_ACTION, ta, "against_id"), lot.name)

	def test_lot_without_ipd_does_not_convert_until_ipd_is_linked(self):
		order, ta = self.make_order_with_ta()
		ppo_qty = flt(frappe.db.get_value(TIME_AND_ACTION, ta, "qty"))
		before_dates = dated_rows(ta)

		# Step 1: link first lot WITHOUT IPD -> must NOT convert.
		lot = new_lot_doc(production_order=order, production_detail=None, item=self.ipd_item)
		state = frappe.db.get_value(TIME_AND_ACTION, ta, ["against", "against_id", "qty"], as_dict=True)
		self.assertEqual((state.against, state.against_id, flt(state.qty)), (PRODUCTION_ORDER, order, ppo_qty))

		# Step 2: link IPD + quantities later -> must convert now.
		add_lot_order_qty(lot.name, 300, 180)
		save_lot(lot.name, production_detail=self.ipd)

		state = frappe.db.get_value(
			TIME_AND_ACTION, ta, ["against", "against_id", "qty", "sizes"], as_dict=True
		)
		self.assertEqual(state.against, LOT)
		self.assertEqual(state.against_id, lot.name)
		self.assertEqual(flt(state.qty), 480.0)
		self.assertEqual(state.sizes, get_sizes(self.ipd))
		self.assertEqual(dated_rows(ta), before_dates)

	def test_second_lot_does_not_convert_ppo_ta(self):
		order, ta = self.make_order_with_ta()

		# First lot linked without IPD (so PPO T&A stays on PPO).
		first = new_lot_doc(production_order=order, production_detail=None, item=self.ipd_item)
		self.assertEqual(frappe.db.get_value(TIME_AND_ACTION, ta, "against"), PRODUCTION_ORDER)

		# Second lot linked WITH IPD -> PPO already has another lot, so do NOT convert.
		second = new_lot_doc(
			production_order=order,
			production_detail=self.ipd,
			item=self.ipd_item,
			quantities=(500,),
		)
		self.assertEqual(
			frappe.db.get_value(TIME_AND_ACTION, ta, ["against", "against_id"]),
			(PRODUCTION_ORDER, order),
		)
		self.assertIsNone(frappe.get_doc(LOT, second.name).time_and_action)

		# Now even setting IPD on first lot must NOT convert because PPO has 2 lots.
		add_lot_order_qty(first.name, 200)
		save_lot(first.name, production_detail=self.ipd)
		self.assertEqual(
			frappe.db.get_value(TIME_AND_ACTION, ta, ["against", "against_id"]),
			(PRODUCTION_ORDER, order),
		)

	def test_lot_with_own_non_cancelled_ta_does_not_convert_ppo_ta(self):
		order, ppo_ta = self.make_order_with_ta()
		lot = make_lot()
		own_ta = create_time_and_action(LOT, lot, self.master.name, START)
		frappe.db.set_value(
			LOT, lot, {"production_order": order, "item": self.ipd_item, "production_detail": None}
		)

		add_lot_order_qty(lot, 600)
		save_lot(lot, production_detail=self.ipd)

		self.assertEqual(
			frappe.db.get_value(TIME_AND_ACTION, ppo_ta, ["against", "against_id"]),
			(PRODUCTION_ORDER, order),
		)
		self.assertEqual(
			frappe.db.get_value(TIME_AND_ACTION, own_ta, ["against", "against_id"]),
			(LOT, lot),
		)

	def test_lot_with_only_cancelled_own_ta_still_converts_ppo_ta(self):
		order, ppo_ta = self.make_order_with_ta()
		lot = make_lot()
		cancelled_ta = create_time_and_action(LOT, lot, self.master.name, START)
		frappe.db.set_value(TIME_AND_ACTION, cancelled_ta, "docstatus", 2)
		frappe.db.set_value(
			LOT, lot, {"production_order": order, "item": self.ipd_item, "production_detail": None}
		)

		add_lot_order_qty(lot, 320)
		save_lot(lot, production_detail=self.ipd)

		state = frappe.db.get_value(TIME_AND_ACTION, ppo_ta, ["against", "against_id", "qty"], as_dict=True)
		self.assertEqual((state.against, state.against_id, flt(state.qty)), (LOT, lot, 320.0))

	def test_dashboard_no_longer_flags_converted_lot_as_ta_not_created(self):
		order, ta = self.make_order_with_ta()
		lot = new_lot_doc(
			production_order=order,
			production_detail=self.ipd,
			item=self.ipd_item,
			quantities=(450,),
		)
		self.assertEqual(frappe.db.get_value(TIME_AND_ACTION, ta, "against_id"), lot.name)

		orders = [{"name": order, "delivery_date": "2026-10-15", "posting_date": "2026-10-01"}]
		lots = [
			{
				"name": lot.name,
				"production_order": order,
				"item": self.ipd_item,
				"total_order_quantity": 450,
			}
		]
		summary = {
			"status": "No Work Order yet",
			"status_rank": 0,
			"purchase_split": None,
			"qty": 450,
			"is_set": False,
			**dict.fromkeys(dashboard.ZERO_FIGURES, 0.0),
		}
		ppos = {
			order: {
				"delivery": "2026-10-15",
				"item": self.ipd_item,
				"item_name": self.ipd_item,
				"boxes": 10,
				"pieces": 450,
				"lot_shares": {lot.name: 450},
			}
		}
		metrics = MagicMock(get_lot_quantity=lambda _name: 450, get_summary=lambda _name: summary)
		with (
			patch.object(dashboard.frappe, "get_list", return_value=orders),
			patch.object(dashboard, "get_lots", return_value=lots),
			patch.object(dashboard, "get_linked_lots", return_value={}),
			patch.object(dashboard, "get_purchase_orders", return_value={}),
			patch.object(dashboard, "get_lots_with_work_orders", return_value=set()),
			patch.object(dashboard, "get_sewing_processes", return_value=[]),
			patch.object(dashboard, "LotMetrics", return_value=metrics),
			patch.object(dashboard, "get_ppo_details", return_value=ppos),
			patch.object(dashboard, "get_product_categories", return_value={}),
		):
			rows = dashboard.get_dashboard_data()["lots"]

		row = next(r for r in rows if r["lot"] == lot.name)
		self.assertFalse(row["ta_not_created"])

	def test_finishing_allocation_row_migrates_from_ppo_to_lot(self):
		make_allocation(UNITS[0], "2026-12-01", [])
		order, ta = self.make_order_with_ta(planned_suppliers={STEPS[-1][0]: [UNITS[0]]})
		rows_before = finishing_web.get_allocation(UNITS[0])["rows"]
		self.assertTrue(any(r["production_order"] == order and not r["lot"] for r in rows_before))

		lot = new_lot_doc(
			production_order=order,
			production_detail=self.ipd,
			item=self.ipd_item,
			quantities=(600,),
		)

		rows_after = finishing_web.get_allocation(UNITS[0])["rows"]
		self.assertFalse(any(r["production_order"] == order for r in rows_after))
		lot_row = next(r for r in rows_after if r["lot"] == lot.name)
		self.assertEqual(lot_row["time_and_action"], ta)

	def test_cutting_allocation_reschedules_when_qty_changes_on_conversion(self):
		order, ta = self.make_order_with_ta()
		ta_doc = frappe.get_doc(TIME_AND_ACTION, ta)
		ta_doc.update(
			{
				"cutting_type": "Machine",
				"cutting_priority": 1,
				"cutting_target": 100,
				"fixed_cutting_start_date": "2026-11-10",
			}
		)
		ta_doc.save()

		lot = new_lot_doc(
			production_order=order,
			production_detail=self.ipd,
			item=self.ipd_item,
			quantities=(350,),
		)
		state = frappe.db.get_value(
			TIME_AND_ACTION, ta, ["against_id", "qty", "cutting_duration"], as_dict=True
		)
		self.assertEqual((state.against_id, flt(state.qty), flt(state.cutting_duration)), (lot.name, 350.0, 3.5))

	def test_convert_existing_ppo_tas_is_not_whitelisted(self):
		self.assertNotIn(convert_existing_ppo_tas, frappe.whitelisted)

	def test_convert_existing_ppo_tas_dry_run_vs_real(self):
		# 1. Single-lot PPO with IPD and no own T&A -> SHOULD convert
		order_ok, ta_ok = self.make_order_with_ta()
		old_qty_ok = flt(frappe.db.get_value(TIME_AND_ACTION, ta_ok, "qty"))
		lot_ok = make_lot(production_order=order_ok)
		frappe.db.set_value(
			LOT, lot_ok, {"production_detail": self.ipd, "item": self.ipd_item, "total_order_quantity": 720}
		)

		# 2. Single-lot PPO WITHOUT IPD -> SKIPPED
		order_no_ipd, ta_no_ipd = self.make_order_with_ta()
		lot_no_ipd = make_lot(production_order=order_no_ipd)
		frappe.db.set_value(LOT, lot_no_ipd, {"production_detail": None, "total_order_quantity": 0})

		# 3. Multi-lot PPO -> SKIPPED
		order_multi, ta_multi = self.make_order_with_ta()
		for qty in (100, 200):
			lot_m = make_lot(production_order=order_multi)
			frappe.db.set_value(LOT, lot_m, {"production_detail": self.ipd, "total_order_quantity": qty})

		# 4. Lot-less PPO -> SKIPPED
		order_empty, ta_empty = self.make_order_with_ta()

		# 5. Single-lot PPO where lot already has own T&A -> SKIPPED
		order_own, ta_own = self.make_order_with_ta()
		lot_own = make_lot()
		create_time_and_action(LOT, lot_own, self.master.name, START)
		frappe.db.set_value(
			LOT, lot_own, {"production_order": order_own, "production_detail": self.ipd, "total_order_quantity": 500}
		)

		# 6. Frozen PPO T&A -> SKIPPED
		order_frozen, ta_frozen = self.make_order_with_ta()
		lot_frozen = make_lot(production_order=order_frozen)
		frappe.db.set_value(LOT, lot_frozen, {"production_detail": self.ipd, "total_order_quantity": 300})
		convert_to_lot_time_and_action(ta_frozen, [lot_frozen])

		# 7. Cancelled PPO T&A -> ignored completely (docstatus == 2)
		order_can, ta_can = self.make_order_with_ta()
		lot_can = make_lot(production_order=order_can)
		frappe.db.set_value(LOT, lot_can, {"production_detail": self.ipd, "total_order_quantity": 300})
		frappe.db.set_value(TIME_AND_ACTION, ta_can, "docstatus", 2)

		# Dry run: reports ta_ok, changes nothing in DB.
		dry = convert_existing_ppo_tas(dry_run=True)
		self.assertTrue(dry["dry_run"])
		self.assertIn((ta_ok, order_ok, lot_ok, old_qty_ok, 720.0), dry["converted"])
		converted_tas = {row[0] for row in dry["converted"]}
		self.assertEqual(converted_tas & {ta_ok, ta_no_ipd, ta_multi, ta_empty, ta_own, ta_frozen, ta_can}, {ta_ok})
		skipped_by_ta = {row[0]: row[2] for row in dry["skipped"]}
		self.assertIn(ta_no_ipd, skipped_by_ta)
		self.assertIn(ta_multi, skipped_by_ta)
		self.assertIn(ta_empty, skipped_by_ta)
		self.assertIn(ta_own, skipped_by_ta)
		self.assertIn(ta_frozen, skipped_by_ta)
		self.assertNotIn(ta_can, skipped_by_ta)
		# DB untouched after dry run
		self.assertEqual(frappe.db.get_value(TIME_AND_ACTION, ta_ok, "against"), PRODUCTION_ORDER)

		# Real run: converts only ta_ok
		real = convert_existing_ppo_tas(dry_run=False)
		self.assertFalse(real["dry_run"])
		self.assertIn((ta_ok, order_ok, lot_ok, old_qty_ok, 720.0), real["converted"])
		state = frappe.db.get_value(
			TIME_AND_ACTION, ta_ok, ["against", "against_id", "item", "qty", "sizes"], as_dict=True
		)
		self.assertEqual(
			(state.against, state.against_id, state.item, flt(state.qty), state.sizes),
			(LOT, lot_ok, self.ipd_item, 720.0, get_sizes(self.ipd)),
		)
		# Others remain untouched on PPO
		for ta_name in (ta_no_ipd, ta_multi, ta_empty, ta_own, ta_frozen, ta_can):
			self.assertEqual(frappe.db.get_value(TIME_AND_ACTION, ta_name, "against"), PRODUCTION_ORDER)

		# Second real run is idempotent: ta_ok is no longer in converted
		second_run = convert_existing_ppo_tas(dry_run=False)
		self.assertNotIn(ta_ok, {row[0] for row in second_run["converted"]})
