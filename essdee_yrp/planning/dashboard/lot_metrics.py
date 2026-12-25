from collections import defaultdict
from functools import cached_property

import frappe
from frappe.utils import cint, flt

from essdee_yrp.finishing.alternative_transfers import get_alternative_transfers
from essdee_yrp.planning.dashboard import ladder
from essdee_yrp.planning.dashboard.production_orders import get_iso_date
from essdee_yrp.planning.dashboard.set_quantities import SetQuantities, count_pieces, get_variant_attributes
from essdee_yrp.purchase_order_approval import get_approval_item_groups

WORK_ORDER = "YRP Work Order"
WORK_ORDER_FIELDS = [
	"name",
	"lot",
	"item",
	"process_name",
	"includes_packing",
	"is_rework",
	"status",
	"docstatus",
	"supplier",
	"supplier_name",
]


def get_sewing_processes():
	setting = frappe.db.get_single_value("SD YRP MRP Settings", "finishing_inward_process")
	details = frappe.get_all("YRP Process Details", fields=["parent", "process_name"], limit_page_length=0)
	used = frappe.db.sql(
		"""select distinct process_name from `tabYRP Work Order`
		where docstatus=1 and ifnull(process_name, '')<>''""",
		pluck=True,
	)
	return ladder.get_sewing_processes(setting, details, used)


def sum_by(query, names):
	"""{key: value} from a two-column grouped query over `names`; empty when there are no names."""
	if not names:
		return {}
	return {key: flt(value) for key, value in frappe.db.sql(query, {"names": tuple(names)})}


class LotMetrics:
	"""Batched ladder facts, quantities and dispatch for many lots; `lots` are SD YRP Lot rows."""

	def __init__(self, lots, sewing_processes=None, *, include_dashboard=False):
		self.lots = {row["name"]: row for row in lots}
		self.names = list(self.lots)
		self.sewing = set(get_sewing_processes() if sewing_processes is None else sewing_processes)
		self.include_dashboard = bool(include_dashboard)

	@cached_property
	def orders(self):
		"""Submitted Work Orders of the lots (rework included; callers filter)."""
		if not self.names:
			return []
		return frappe.get_list(
			WORK_ORDER,
			filters={"lot": ["in", self.names], "docstatus": 1},
			fields=WORK_ORDER_FIELDS,
			order_by="creation asc",
			limit_page_length=0,
		)

	@cached_property
	def orders_by_lot(self):
		result = defaultdict(list)
		for order in self.orders:
			result[order["lot"]].append(order)
		return result

	def get_production_orders(self, lot):
		return [order for order in self.orders_by_lot[lot] if not cint(order["is_rework"])]

	@cached_property
	def item_totals(self):
		"""{work order: {planned, delivered, received}} from Calculated Items."""
		names = [order["name"] for order in self.orders]
		rows = (
			frappe.db.sql(
				"""select parent, sum(quantity), sum(delivered_quantity), sum(received_qty)
			from `tabYRP Work Order Calculated Item`
			where parenttype='YRP Work Order' and parent in %(names)s group by parent""",
				{"names": tuple(names)},
			)
			if names
			else []
		)
		return {
			parent: {"planned": flt(planned), "delivered": flt(delivered), "received": flt(received)}
			for parent, planned, delivered, received in rows
		}

	def get_order_total(self, order, key):
		return self.item_totals.get(order["name"], {}).get(key, 0.0)

	@cached_property
	def sets(self):
		return SetQuantities(self.lots, self.orders)

	@cached_property
	def packed_order_received(self):
		"""{work order: packed pieces} from non-return packing GRNs; matches LotProcesses.packed.

		For legacy (`packing_calculation_version < 2`) packing WOs, GRN items record boxes so they
		are multiplied by `packing_combo`; version >= 2 GRNs record packed sets/pieces. Set items
		are multiplied by `parts_count`.
		"""
		packing = [order for order in self.orders if cint(order.get("includes_packing"))]
		names = [order["name"] for order in packing]
		if not names:
			return {}
		rows = frappe.db.sql(
			"""select g.against_id, g.packing_calculation_version, sum(gi.quantity)
			from `tabYRP Goods Received Note` g join `tabYRP Goods Received Note Item` gi on gi.parent=g.name
			where g.against='YRP Work Order' and g.docstatus=1 and g.is_return=0 and g.against_id in %(names)s
			group by g.against_id, g.packing_calculation_version""",
			{"names": tuple(names)},
		)
		if not rows:
			return {}
		lot_of = {order["name"]: order["lot"] for order in packing}
		missing_combo_ipds = sorted(
			{
				self.lots[lot].get("production_detail")
				for lot in set(lot_of.values())
				if lot in self.lots
				and not flt(self.lots[lot].get("packing_combo"))
				and self.lots[lot].get("production_detail")
			}
		)
		ipd_combos = (
			dict(
				frappe.get_all(
					"YRP Item Production Detail",
					filters={"name": ["in", missing_combo_ipds]},
					fields=["name", "packing_combo"],
					as_list=True,
					limit_page_length=0,
				)
			)
			if missing_combo_ipds
			else {}
		)
		result = defaultdict(float)
		for work_order, version, quantity in rows:
			lot = lot_of[work_order]
			lot_row = self.lots.get(lot) or {}
			combo = (
				1
				if cint(version) >= 2
				else (flt(lot_row.get("packing_combo")) or flt(ipd_combos.get(lot_row.get("production_detail"))))
			)
			parts_count = self.sets.get_parts_count(lot)
			result[work_order] += flt(quantity) * flt(combo) * parts_count
		return dict(result)

	def get_lot_quantity(self, lot):
		"""Lot order pieces; a set-item lot sums all its component part pieces."""
		if self.sets.is_set(lot):
			return self.sets.get_lot_pieces(lot)
		return flt(self.lots[lot].get("total_order_quantity"))

	def get_received(self, lot, orders):
		"""Pieces the Work Orders received; packing WOs with GRNs use GRN packed pieces, and set lots convert whole-set rows."""
		if not orders:
			return 0.0
		total = 0.0
		calc_orders = orders
		if any(cint(order.get("includes_packing")) for order in orders):
			packed_grns = self.packed_order_received
			if packed_grns:
				calc_orders = []
				for order in orders:
					if cint(order.get("includes_packing")) and order["name"] in packed_grns:
						total += packed_grns[order["name"]]
					else:
						calc_orders.append(order)
		if not calc_orders:
			return total
		if self.sets.is_set(lot):
			return total + self.sets.get_received_pieces(lot, calc_orders)
		return total + sum(self.get_order_total(order, "received") for order in calc_orders)

	def get_delivered(self, lot, orders):
		"""Pieces delivered to the Work Orders; a set-item lot converts whole-set rows to component pieces."""
		if not orders:
			return 0.0
		if self.sets.is_set(lot) and any(order["name"] in self.sets.delivered_rows for order in orders):
			return self.sets.get_delivered_pieces(lot, orders)
		return sum(self.get_order_total(order, "delivered") for order in orders)

	@cached_property
	def order_quantities(self):
		"""{lot: (planned, cut)} from Lot Order Details."""
		rows = (
			frappe.db.sql(
				"""select parent, ifnull(sum(quantity), 0), ifnull(sum(cut_qty), 0) from `tabSD YRP Lot Order Detail`
			where parenttype='SD YRP Lot' and parent in %(names)s group by parent""",
				{"names": tuple(self.names)},
			)
			if self.names
			else []
		)
		return {parent: (flt(planned), flt(cut)) for parent, planned, cut in rows}

	@cached_property
	def cutting_statuses(self):
		rows = (
			frappe.db.sql(
				"""select lot, cp_status from `tabSD YRP Cutting Plan`
			where docstatus=1 and ifnull(cp_status, '')<>'Cancelled' and lot in %(names)s""",
				{"names": tuple(self.names)},
			)
			if self.names
			else []
		)
		statuses = defaultdict(list)
		for lot, status in rows:
			statuses[lot].append(status)
		return {lot: ladder.get_best_cutting_status(values) for lot, values in statuses.items()}

	@cached_property
	def cutting_dates(self):
		"""{lot: (cutting_start_date, cutting_end_date)} from submitted non-cancelled Cutting Plans."""
		if not self.names:
			return {}
		rows = frappe.db.sql(
			"""select lot, min(cutting_start_date), max(cutting_end_date)
			from `tabSD YRP Cutting Plan`
			where docstatus=1 and ifnull(cp_status, '')<>'Cancelled' and lot in %(names)s
			group by lot""",
			{"names": tuple(self.names)},
		)
		return {
			lot: (get_iso_date(start_date), get_iso_date(end_date))
			for lot, start_date, end_date in rows
		}

	@cached_property
	def lay_sheets(self):
		return sum_by(
			"""select cp.lot, count(*) from `tabSD YRP Cutting LaySheet` ls
			join `tabSD YRP Cutting Plan` cp on cp.name=ls.cutting_plan
			where cp.lot in %(names)s and cp.docstatus=1 and ifnull(ls.status, '')<>'Cancelled'
			group by cp.lot""",
			self.names,
		)

	@cached_property
	def cutting_delivered(self):
		"""Cutting Work Orders with a submitted Delivery Challan."""
		names = [order["name"] for order in self.orders if order["process_name"] == ladder.CUTTING_PROCESS]
		if not names:
			return set()
		return set(
			frappe.db.sql(
				"""select distinct work_order from `tabYRP Delivery Challan`
			where docstatus=1 and work_order in %(names)s""",
				{"names": tuple(names)},
				pluck=True,
			)
		)

	@cached_property
	def fabric_routes(self):
		"""{lot: [process list per cloth IPD]} from the IPD Fabric Processes of the lot's cloth IPDs."""
		rows = (
			frappe.db.sql(
				"""select distinct fd.parent, fp.parent, fp.sequence, fp.idx, fp.fabric_process
			from `tabSD YRP Lot Fabric Detail` fd
			join `tabSD YRP IPD Fabric Process` fp on fp.parent=fd.production_detail
			where fd.parenttype='SD YRP Lot' and fd.parent in %(names)s
			order by fp.parent, fp.sequence, fp.idx""",
				{"names": tuple(self.names)},
			)
			if self.names
			else []
		)
		routes = defaultdict(lambda: defaultdict(list))
		for lot, ipd, _sequence, _idx, process in rows:
			routes[lot][ipd].append(process)
		return {lot: list(by_ipd.values()) for lot, by_ipd in routes.items()}

	@cached_property
	def fabric_steps(self):
		"""{lot: {fabric process: step}} over the lot's cloth routes."""
		return {lot: ladder.get_fabric_steps(routes) for lot, routes in self.fabric_routes.items()}

	@cached_property
	def purchase_lines(self):
		"""{lot: [(purchase order, uom, ordered, received)]} of submitted non-Development POs in the MRP Settings Approval Item Groups; folding lots skipped."""
		if not self.names:
			return {}
		rows = frappe.db.sql(
			"""select pi.lot, pi.parent, pi.uom,
			sum(pi.qty - ifnull(pi.cancelled_quantity, 0)), sum(ifnull(pi.received_qty, 0))
			from `tabPurchase Order Item` pi
			join `tabPurchase Order` po on po.name=pi.parent
			join `tabSD YRP Lot` lot on lot.name=pi.lot
			join `tabItem` item on item.name=pi.item_code
			left join `tabItem` template on template.name=item.variant_of
			where pi.parenttype='Purchase Order' and pi.lot in %(names)s and po.docstatus=1
			and ifnull(po.is_development, 0)=0 and ifnull(lot.is_folding_lot, 0)=0
			and (item.item_group in %(groups)s or template.item_group in %(groups)s)
			group by pi.lot, pi.parent, pi.uom
			order by pi.parent, pi.uom""",
			{"names": tuple(self.names), "groups": tuple(sorted(get_approval_item_groups()))},
		)
		result = defaultdict(list)
		for lot, order, uom, ordered, received in rows:
			result[lot].append((order, uom or "", flt(ordered), flt(received)))
		return result

	@cached_property
	def purchase_totals(self):
		"""{lot: (ordered, received)} over the lot's purchase lines, all units together."""
		return {
			lot: (sum(line[2] for line in lines), sum(line[3] for line in lines))
			for lot, lines in self.purchase_lines.items()
		}

	def get_purchase_summary(self, lot):
		"""Ordered and received per unit and the PO names of the lot's purchase lines; None without such a PO."""
		lines = self.purchase_lines.get(lot)
		if not lines:
			return None
		units = defaultdict(lambda: [0.0, 0.0])
		for _order, uom, ordered, received in lines:
			units[uom][0] += ordered
			units[uom][1] += received
		return {
			"units": [
				{"uom": uom, "ordered": flt(ordered, 3), "received": flt(received, 3)}
				for uom, (ordered, received) in sorted(units.items())
			],
			"purchase_orders": sorted({line[0] for line in lines}),
		}

	def get_purchase_status(self, lot):
		return ladder.get_purchase_status(*self.purchase_totals.get(lot, (0.0, 0.0)))

	@cached_property
	def purchase_order_statuses(self):
		"""{purchase order: status} for the POs referenced by `purchase_lines`."""
		names = sorted({line[0] for lines in self.purchase_lines.values() for line in lines})
		if not names:
			return {}
		return dict(
			frappe.get_all(
				"Purchase Order",
				filters={"name": ["in", names]},
				fields=["name", "status"],
				as_list=True,
				limit_page_length=0,
			)
		)

	def get_purchase_orders(self, lot):
		"""[{name, status}] of qualifying Purchase Orders for `lot`, sorted by name."""
		lines = self.purchase_lines.get(lot)
		if not lines:
			return []
		statuses = self.purchase_order_statuses
		return [{"name": name, "status": statuses.get(name)} for name in sorted({line[0] for line in lines})]

	@cached_property
	def fabric_deliveries(self):
		"""{lot: {process: delivered qty}} of production Work Order deliverables, for lots with Work Orders still on PO."""
		names = [
			name
			for name in self.names
			if self.orders_by_lot[name] and self.get_purchase_status(name) == ladder.PO_CREATED
		]
		if not names:
			return {}
		rows = frappe.db.sql(
			"""select wo.lot, wo.process_name, sum(d.qty - ifnull(d.pending_quantity, 0))
			from `tabYRP Work Order Deliverables` d
			join `tabYRP Work Order` wo on wo.name=d.parent
			where d.parenttype='YRP Work Order' and wo.docstatus=1 and ifnull(wo.is_rework, 0)=0
			and wo.lot in %(names)s
			group by wo.lot, wo.process_name""",
			{"names": tuple(names)},
		)
		result = defaultdict(dict)
		for lot, process, delivered in rows:
			result[lot][process] = flt(delivered)
		return result

	def get_moved_quantity(self, lot):
		"""PO quantity delivered into the first process of the lot's cloth routes."""
		first = {route[0] for route in self.fabric_routes.get(lot, []) if route}
		return sum(qty for process, qty in self.fabric_deliveries.get(lot, {}).items() if process in first)

	def get_purchase_split(self, lot, status, basis):
		"""PO Created share of a lot with Work Orders still in a fabric stage; None when nothing is left on PO."""
		if not self.orders_by_lot[lot]:
			return None
		ordered, _received = self.purchase_totals.get(lot, (0.0, 0.0))
		pieces = ladder.get_po_created_pieces(
			status, self.get_purchase_status(lot), basis, ordered, self.get_moved_quantity(lot)
		)
		if pieces <= 0:
			return None
		rank = ladder.get_status_rank(ladder.PO_CREATED, 0)
		return {"status": ladder.PO_CREATED, "status_rank": rank, "pieces": flt(pieces, 3)}

	@cached_property
	def finishing_plans(self):
		"""Readable Finishing Plans of the lots that have an IPD (get_ocr_details counts no others)."""
		with_ipd = [name for name, row in self.lots.items() if row.get("production_detail")]
		if not with_ipd:
			return []
		return frappe.get_list(
			"SD YRP Finishing Plan",
			filters={"lot": ["in", with_ipd]},
			fields=["name", "lot", "work_order", "pieces_per_box"],
			order_by="name asc",
			limit_page_length=0,
		)

	@cached_property
	def finishing_plans_by_lot(self):
		result = defaultdict(list)
		for plan in self.finishing_plans:
			result[plan["lot"]].append(plan["name"])
		return result

	def get_finishing_plans(self, lot):
		return self.finishing_plans_by_lot[lot]

	@cached_property
	def finishing_plan_grn_totals(self):
		"""{lot: (received_pcs, dispatched_pcs)} from SD YRP Finishing Plan GRN Detail.

		Non-batch-tracked Finishing Plans store GRN quantity/dispatched in boxes while
		batch-tracked plans store sets/pieces; `multiplier` converts both to component
		pieces (multiplying set-item lots by their configured part count).
		"""
		plans = self.finishing_plans
		if not plans:
			return {}
		plan_names = [row["name"] for row in plans]
		grn_rows = frappe.db.sql(
			"""select parent, sum(ifnull(quantity, 0)), sum(ifnull(dispatched, 0))
			from `tabSD YRP Finishing Plan GRN Detail`
			where parenttype='SD YRP Finishing Plan' and parent in %(names)s group by parent""",
			{"names": tuple(plan_names)},
		)
		if not grn_rows:
			return {}
		grn_by_plan = {parent: (flt(qty), flt(disp)) for parent, qty, disp in grn_rows}
		tracked = self.get_batch_tracked_orders(
			[row["work_order"] for row in plans if row.get("work_order") and row["name"] in grn_by_plan]
		)
		result = {}
		for plan in plans:
			if plan["name"] not in grn_by_plan:
				continue
			lot = plan["lot"]
			entry = result.setdefault(lot, [0.0, 0.0])
			multiplier = (
				ladder.get_dispatch_multiplier(plan.get("work_order") in tracked, plan["pieces_per_box"])
				* self.sets.get_parts_count(lot)
			)
			received_raw, dispatched_raw = grn_by_plan[plan["name"]]
			entry[0] += received_raw * multiplier
			entry[1] += dispatched_raw * multiplier
		return {lot: (flt(rec, 3), flt(disp, 3)) for lot, (rec, disp) in result.items()}

	@cached_property
	def finishing_plan_dc_totals(self):
		"""{lot: delivered} from SD YRP Finishing Plan Detail (`dc_qty`) in garment pieces.

		`SD YRP Finishing Plan Detail.dc_qty` is recorded in component pieces (one row per part
		for set items); any whole-set variant without a part attribute is multiplied by its part count.
		"""
		plans = self.finishing_plans
		if not plans:
			return {}
		normal_plans = [plan for plan in plans if not self.sets.is_set(plan["lot"])]
		set_plans = [plan for plan in plans if self.sets.is_set(plan["lot"])]
		result = defaultdict(float)
		if normal_plans:
			dc_qty = sum_by(
				"""select parent, sum(ifnull(dc_qty, 0)) from `tabSD YRP Finishing Plan Detail`
				where parenttype='SD YRP Finishing Plan' and parent in %(names)s group by parent""",
				[plan["name"] for plan in normal_plans],
			)
			for plan in normal_plans:
				result[plan["lot"]] += dc_qty.get(plan["name"], 0.0)
		if set_plans:
			plan_lot = {plan["name"]: plan["lot"] for plan in set_plans}
			rows_by_lot = defaultdict(list)
			for parent, variant, set_combination, qty in frappe.db.sql(
				"""select parent, item_variant, set_combination, ifnull(dc_qty, 0)
				from `tabSD YRP Finishing Plan Detail`
				where parenttype='SD YRP Finishing Plan' and parent in %(names)s and ifnull(dc_qty, 0)<>0""",
				{"names": tuple(plan_lot)},
			):
				rows_by_lot[plan_lot[parent]].append((variant, set_combination, flt(qty)))
			if rows_by_lot:
				known = self.sets.variant_attributes
				missing = {
					row[0] for rows in rows_by_lot.values() for row in rows if row[0] and row[0] not in known
				}
				attributes = {**known, **get_variant_attributes(missing)} if missing else known
				for lot, rows in rows_by_lot.items():
					part_attr, _size_attr = self.sets.attributes_by_lot[lot]
					result[lot] += count_pieces(rows, attributes, part_attr, self.sets.get_parts_count(lot))
		return {plan["lot"]: flt(result.get(plan["lot"], 0.0), 3) for plan in plans}

	@cached_property
	def finishing_plan_totals(self):
		"""{lot: {delivered, received, dispatch}} for Dashboard packing/dispatch totals in component pieces."""
		plans = self.finishing_plans
		if not plans:
			return {}
		dc_totals = self.finishing_plan_dc_totals
		grn_totals = self.finishing_plan_grn_totals
		result = {}
		for plan in plans:
			lot = plan["lot"]
			if lot in result:
				continue
			received, dispatched = grn_totals.get(lot, (0.0, 0.0))
			result[lot] = {
				"delivered": flt(dc_totals.get(lot, 0.0), 3),
				"received": flt(received, 3),
				"dispatch": flt(dispatched, 3),
			}
		return result

	@cached_property
	def dispatch(self):
		"""{lot: dispatched pieces}, the batched `get_ocr_details(lot)["total_dispatch"]`."""
		return {lot: disp for lot, (_rec, disp) in self.finishing_plan_grn_totals.items()}

	@cached_property
	def alternatives(self):
		"""{lot: [alternative lot rows]} of the pieces each lot moved to alternative lots."""
		return get_alternative_transfers(self.names)

	def get_alternative_quantity(self, lot):
		return sum(row["quantity"] for row in self.alternatives.get(lot, []))

	def get_batch_tracked_orders(self, work_orders):
		if not work_orders:
			return set()
		return set(
			frappe.get_all(
				"YRP Goods Received Note",
				filters={
					"against": WORK_ORDER,
					"against_id": ["in", work_orders],
					"docstatus": 1,
					"is_return": 0,
					"packing_calculation_version": [">=", 1],
				},
				pluck="against_id",
				limit_page_length=0,
			)
		)

	def get_facts(self, lot):
		planned, cut = self.order_quantities.get(lot, (0.0, 0.0))
		orders = self.get_production_orders(lot)
		sewing = [order for order in orders if order["process_name"] in self.sewing]
		packing = [order for order in self.orders_by_lot[lot] if cint(order["includes_packing"])]
		cutting = [order["name"] for order in orders if order["process_name"] == ladder.CUTTING_PROCESS]
		fabric_process, fabric_step = ladder.get_fabric_process(orders, self.fabric_steps.get(lot, {}))
		return {
			"planned": planned,
			"cut": cut,
			"dispatch": self.dispatch.get(lot, 0.0),
			"to_alternative": self.get_alternative_quantity(lot),
			"pack_delivered": self.get_delivered(lot, packing),
			"sewing_delivered": self.get_delivered(lot, sewing),
			"sewing_received": self.get_received(lot, sewing),
			"cutting_status": self.cutting_statuses.get(lot, ""),
			"lay_sheets": self.lay_sheets.get(lot, 0),
			"has_work_order": bool(self.orders_by_lot[lot]),
			"has_cutting_plan": lot in self.cutting_statuses,
			"has_cutting_work_order": bool(cutting),
			"is_cutting_delivered": any(name in self.cutting_delivered for name in cutting),
			"fabric_process": fabric_process,
			"fabric_step": fabric_step,
			"purchase_status": self.get_purchase_status(lot),
		}

	@cached_property
	def process_deliverables_received(self):
		"""{(lot, process_name): (delivered, received)} over non-rework fabric/cutting Work Orders.

		Sewing and Packing totals come from Calculated Items and Finishing Plans, so their
		Deliverables/Receivables rows are excluded from these dashboard queries.
		"""
		deliverable_orders = [
			order
			for order in self.orders
			if not cint(order["is_rework"])
			and not cint(order["includes_packing"])
			and order["process_name"] not in self.sewing
		]
		if not deliverable_orders:
			return {}
		order_key = {order["name"]: (order["lot"], order["process_name"]) for order in deliverable_orders}
		delivered = defaultdict(float)
		for parent, qty in frappe.db.sql(
			"""select parent, sum(ifnull(qty, 0) - ifnull(pending_quantity, 0))
			from `tabYRP Work Order Deliverables`
			where parenttype='YRP Work Order' and parent in %(names)s group by parent""",
			{"names": tuple(order_key)},
		):
			delivered[order_key[parent]] += flt(qty)
		receivable_names = [
			order["name"]
			for order in deliverable_orders
			if order["process_name"] != ladder.CUTTING_PROCESS
		]
		received = defaultdict(float)
		if receivable_names:
			for parent, qty in frappe.db.sql(
				"""select parent, sum(ifnull(qty, 0) - ifnull(pending_quantity, 0))
				from `tabYRP Work Order Receivables`
				where parenttype='YRP Work Order' and parent in %(names)s group by parent""",
				{"names": tuple(receivable_names)},
			):
				received[order_key[parent]] += flt(qty)
		keys = set(delivered) | set(received)
		return {key: (flt(delivered[key], 3), flt(received[key], 3)) for key in keys}

	def get_process_totals(self, lot, status, facts=None, quantities=None, is_set=False):
		"""(delivered, received, delivered_uom, received_uom) of the lot's current process Work Orders."""
		if not status:
			return 0.0, 0.0, None, None
		if status not in ladder.STATUS_ORDER:
			delivered, received = self.process_deliverables_received.get((lot, status), (0.0, 0.0))
			return delivered, received, "Kg", "Kg"
		facts = facts or {}
		quantities = quantities or {}
		piece_uom = "pcs"
		if status in ("In cutting", "Waiting for sewing"):
			delivered = self.process_deliverables_received.get((lot, ladder.CUTTING_PROCESS), (0.0, 0.0))[0]
			return flt(delivered, 3), flt(quantities.get("cut"), 3), "Kg", piece_uom
		if status in ("In sewing", "Ready for packing"):
			return flt(facts.get("sewing_delivered"), 3), flt(quantities.get("stitch"), 3), "pcs", piece_uom
		if status in ("Packing in progress", "Dispatched"):
			fp = self.finishing_plan_totals.get(lot)
			if fp is not None:
				return fp["delivered"], fp["received"], piece_uom, piece_uom
			return flt(facts.get("pack_delivered"), 3), flt(quantities.get("packed"), 3), "pcs", piece_uom
		return 0.0, 0.0, None, None

	def get_summary(self, lot, *, include_dashboard=None):
		"""Status, quantities and dispatch of one lot as the Dashboard and PPO Tracking show them.

		Dashboard-only fields (`previous_stage`, `process_delivered`, `process_received`,
		`purchase_orders`, `cutting_start_date`, `cutting_end_date`) are computed only when
		`include_dashboard` (or `self.include_dashboard`) is True so non-dashboard callers
		such as PPO Tracking do not pay for those queries.
		"""
		facts = self.get_facts(lot)
		orders = self.get_production_orders(lot)
		total = ladder.get_basis(facts["planned"], facts["cut"])
		status = ladder.get_lot_status(facts)
		quantities = ladder.get_lot_quantities(
			orders, lambda chosen: self.get_received(lot, chosen), self.sewing
		)
		quantity = self.get_lot_quantity(lot)
		is_set = self.sets.is_set(lot)
		summary = {
			"status": status,
			"status_rank": ladder.get_status_rank(status, facts["fabric_step"]),
			"planned": facts["planned"],
			"order_cut": facts["cut"],
			**quantities,
			"total": total,
			"dispatch": facts["dispatch"],
			"to_alternative": facts["to_alternative"],
			"alternatives": self.alternatives.get(lot, []),
			"qty": quantity,
			"is_set": is_set,
			"purchase_split": self.get_purchase_split(lot, status, quantities["cut"] or quantity),
		}
		if self.include_dashboard if include_dashboard is None else include_dashboard:
			process_delivered, process_received, delivered_uom, received_uom = self.get_process_totals(
				lot, status, facts, quantities, is_set
			)
			stage_orders = orders
			if status == "Dispatched" and not any(cint(o.get("includes_packing")) for o in orders):
				stage_orders = self.orders_by_lot[lot]
			cutting_start_date, cutting_end_date = self.cutting_dates.get(lot, (None, None))
			summary.update(
				{
					"previous_stage": ladder.get_previous_stage(
						status,
						self.fabric_routes.get(lot, []),
						stage_orders,
						self.sewing,
						lot_item=self.lots[lot].get("item"),
					),
					"process_delivered": process_delivered,
					"process_received": process_received,
					"process_delivered_uom": delivered_uom,
					"process_received_uom": received_uom,
					"purchase_orders": self.get_purchase_orders(lot),
					"cutting_start_date": cutting_start_date,
					"cutting_end_date": cutting_end_date,
				}
			)
		return summary
