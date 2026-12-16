from unittest import TestCase
from unittest.mock import patch

from essdee_yrp.planning import web_workspace


class TestPlanningReportsSection(TestCase):
	def production(self, multi_ccr, ppo):
		with (
			patch.object(web_workspace, "can_run_desk_report", return_value=False),
			patch.object(web_workspace.cutting_reports, "get_report_permissions", return_value={"multi-ccr": multi_ccr}),
			patch("essdee_yrp.planning.reports.production_quantities.can_read", return_value=False),
			patch.object(web_workspace.frappe, "has_permission", side_effect=lambda doctype, ptype: doctype == "YRP Production Order" and ppo),
		):
			return web_workspace._reports_section({}, {})["production"]

	def test_multi_ccr_and_ppo_follow_source_access(self):
		self.assertEqual(self.production(True, True), {
			"multi_ccr": {"label": "Multi CCR", "can_read": True},
			"ppo_report": {"label": "PPO Report", "can_read": True, "can_export": True},
		})
		self.assertEqual(self.production(False, False), {})


class TestPlanningBoxStickerSection(TestCase):
	def sections(self, granted):
		empty = {"sections": {}}
		with (
			patch.object(web_workspace.sewing_workspace, "get_capabilities", return_value=empty),
			patch.object(web_workspace.finishing_workspace, "get_capabilities", return_value=empty),
			patch.object(web_workspace.sales_workspace, "get_capabilities", return_value=empty),
			patch.object(web_workspace.fabric_store_workspace, "get_capabilities", return_value=empty),
			patch.object(web_workspace.cutting_capabilities, "get_capabilities", return_value={}),
			patch.object(web_workspace, "_reports_section", return_value={"can_read": False}),
			patch.object(
				web_workspace.frappe, "has_permission",
				side_effect=lambda doctype, ptype, doc=None: doctype == "SD YRP Box Sticker Print" and ptype in granted,
			),
		):
			return web_workspace.get_capabilities()["sections"]

	def test_box_sticker_card_follows_box_sticker_print_read(self):
		self.assertEqual(self.sections({"read", "create"}), {"box_stickers": {
			"label": "Box Sticker Print", "can_read": True, "can_create": True, "can_write": False, "can_submit": False,
		}})
		self.assertEqual(self.sections({"create"}), {})


class TestPlanningStockTransfersSection(TestCase):
	def sections(self, store_sections):
		empty = {"sections": {}}
		with (
			patch.object(web_workspace.sewing_workspace, "get_capabilities", return_value=empty),
			patch.object(web_workspace.finishing_workspace, "get_capabilities", return_value=empty),
			patch.object(web_workspace.sales_workspace, "get_capabilities", return_value=empty),
			patch.object(web_workspace.fabric_store_workspace, "get_capabilities", return_value={"sections": store_sections}),
			patch.object(web_workspace.cutting_capabilities, "get_capabilities", return_value={}),
			patch.object(web_workspace, "_reports_section", return_value={"can_read": False}),
			patch.object(web_workspace.frappe, "has_permission", return_value=False),
		):
			return web_workspace.get_capabilities()["sections"]

	def test_stock_transfers_card_follows_fabric_store_operations(self):
		operations = {"stock_update": {"doctype": "YRP Stock Update", "can_read": True}}
		self.assertEqual(self.sections({"stock_transfers": {"label": "Stock Transfers", "operations": operations}}), {
			"stock_transfers": {"can_read": True, "label": "Stock Transfers", "operations": operations},
		})
		self.assertEqual(self.sections({}), {})


class TestPlanningReworkAndPurchaseOrderSections(TestCase):
	def sections(self, finishing_sections, store_sections):
		empty = {"sections": {}}
		with (
			patch.object(web_workspace.sewing_workspace, "get_capabilities", return_value=empty),
			patch.object(web_workspace.finishing_workspace, "get_capabilities", return_value={"sections": finishing_sections}),
			patch.object(web_workspace.sales_workspace, "get_capabilities", return_value=empty),
			patch.object(web_workspace.fabric_store_workspace, "get_capabilities", return_value={"sections": store_sections}),
			patch.object(web_workspace.cutting_capabilities, "get_capabilities", return_value={}),
			patch.object(web_workspace, "_reports_section", return_value={"can_read": False}),
			patch.object(web_workspace.frappe, "has_permission", return_value=False),
		):
			return web_workspace.get_capabilities()["sections"]

	def test_cards_follow_finishing_rework_and_store_purchase_order_read(self):
		rework = {"label": "Rework Details", "can_read": True, "can_write": False}
		purchase_orders = {"label": "Purchase Orders", "can_read": True, "can_create": False}
		self.assertEqual(
			self.sections({"rework_details": rework}, {"purchase_orders": purchase_orders}),
			{"rework_details": rework, "purchase_orders": purchase_orders},
		)
		self.assertEqual(self.sections({}, {}), {})


class TestPlanningDashboardSection(TestCase):
	def sections(self, readable):
		empty = {"sections": {}}
		with (
			patch.object(web_workspace.sewing_workspace, "get_capabilities", return_value=empty),
			patch.object(web_workspace.finishing_workspace, "get_capabilities", return_value=empty),
			patch.object(web_workspace.sales_workspace, "get_capabilities", return_value=empty),
			patch.object(web_workspace.fabric_store_workspace, "get_capabilities", return_value=empty),
			patch.object(web_workspace.cutting_capabilities, "get_capabilities", return_value={}),
			patch.object(web_workspace, "_reports_section", return_value={"can_read": False}),
			patch.object(
				web_workspace.frappe, "has_permission",
				side_effect=lambda doctype, ptype="read", doc=None: ptype == "read" and doctype in readable,
			),
		):
			return web_workspace.get_capabilities()["sections"]

	def test_dashboard_is_the_first_card_when_lots_ppos_work_and_finishing_plans_are_readable(self):
		sections = self.sections({"SD YRP Lot", "YRP Production Order", "YRP Work Order", "SD YRP Finishing Plan"})
		self.assertEqual(next(iter(sections)), "dashboard")
		self.assertEqual(sections["dashboard"], {"label": "Dashboard", "can_read": True})

	def test_dashboard_is_hidden_without_work_order_read(self):
		self.assertNotIn("dashboard", self.sections({"SD YRP Lot", "YRP Production Order"}))


class TestPlanningTimeAndActionSection(TestCase):
	def sections(self, granted):
		empty = {"sections": {}}
		with (
			patch.object(web_workspace.sewing_workspace, "get_capabilities", return_value=empty),
			patch.object(web_workspace.finishing_workspace, "get_capabilities", return_value=empty),
			patch.object(web_workspace.sales_workspace, "get_capabilities", return_value=empty),
			patch.object(web_workspace.fabric_store_workspace, "get_capabilities", return_value=empty),
			patch.object(web_workspace.cutting_capabilities, "get_capabilities", return_value={}),
			patch.object(web_workspace, "_reports_section", return_value={"can_read": False}),
			patch.object(
				web_workspace.frappe, "has_permission",
				side_effect=lambda doctype, ptype, doc=None: doctype == "SD YRP Time and Action" and ptype in granted,
			),
		):
			return web_workspace.get_capabilities()["sections"]

	def test_time_and_action_update_card_follows_time_and_action_read(self):
		self.assertEqual(self.sections({"read", "write"})["time_and_action_update"], {
			"label": "Time and Action Update", "can_read": True, "can_write": True, "can_create": False,
		})
		self.assertEqual(self.sections({"write"}), {})

	def test_time_and_action_sheet_card_needs_only_time_and_action_read(self):
		self.assertEqual(self.sections({"read"})["time_and_action_sheet"], {"label": "Time and Action", "can_read": True})
		self.assertNotIn("time_and_action_sheet", self.sections({"write"}))


class TestPlanningActionMasterSection(TestCase):
	def sections(self, granted, doctype="SD YRP Action Master"):
		empty = {"sections": {}}
		with (
			patch.object(web_workspace.sewing_workspace, "get_capabilities", return_value=empty),
			patch.object(web_workspace.finishing_workspace, "get_capabilities", return_value=empty),
			patch.object(web_workspace.sales_workspace, "get_capabilities", return_value=empty),
			patch.object(web_workspace.fabric_store_workspace, "get_capabilities", return_value=empty),
			patch.object(web_workspace.cutting_capabilities, "get_capabilities", return_value={}),
			patch.object(web_workspace, "_reports_section", return_value={"can_read": False}),
			patch.object(
				web_workspace.frappe, "has_permission",
				side_effect=lambda name, ptype, doc=None: name == doctype and ptype in granted,
			),
		):
			return web_workspace.get_capabilities()["sections"]

	def test_action_master_card_follows_action_master_permissions(self):
		self.assertEqual(self.sections({"read", "write", "create", "submit", "cancel", "amend"}), {"action_masters": {
			"label": "Action Master", "can_read": True, "can_write": True, "can_create": True,
			"can_submit": True, "can_cancel": True, "can_amend": True,
		}})
		self.assertEqual(self.sections({"read"})["action_masters"]["can_submit"], False)
		self.assertEqual(self.sections({"write"}), {})

	def test_action_master_template_card_follows_template_permissions(self):
		sections = self.sections({"read", "create"}, "SD YRP Action Master Template")
		self.assertEqual(sections, {"action_master_templates": {
			"label": "Action Master Template", "can_read": True, "can_write": False, "can_create": True,
		}})


class TestPlanningMerchCardSections(TestCase):
	def sections(self, granted, doctype="YRP Item Production Detail"):
		empty = {"sections": {}}
		with (
			patch.object(web_workspace.sewing_workspace, "get_capabilities", return_value=empty),
			patch.object(web_workspace.finishing_workspace, "get_capabilities", return_value=empty),
			patch.object(web_workspace.sales_workspace, "get_capabilities", return_value=empty),
			patch.object(web_workspace.fabric_store_workspace, "get_capabilities", return_value=empty),
			patch.object(web_workspace.cutting_capabilities, "get_capabilities", return_value={}),
			patch.object(web_workspace, "_reports_section", return_value={"can_read": False}),
			patch.object(
				web_workspace.frappe, "has_permission",
				side_effect=lambda name, ptype, doc=None: name == doctype and ptype in granted,
			),
		):
			return web_workspace.get_capabilities()["sections"]

	def test_ipd_card_follows_item_production_detail_permissions(self):
		self.assertEqual(self.sections({"read", "create"}), {"item_production_details": {
			"label": "Item Production Detail", "can_read": True, "can_create": True,
		}})
		self.assertEqual(self.sections({"create"}), {})

	def test_process_cost_card_follows_process_cost_permissions(self):
		self.assertEqual(self.sections({"read"}, "YRP Process Cost"), {"process_costs": {
			"label": "Process Cost", "can_read": True, "can_create": False,
		}})
		self.assertEqual(self.sections({"create"}, "YRP Process Cost"), {})


class TestPlanningProductSeasonSection(TestCase):
	def sections(self, granted):
		empty = {"sections": {}}
		with (
			patch.object(web_workspace.sewing_workspace, "get_capabilities", return_value=empty),
			patch.object(web_workspace.finishing_workspace, "get_capabilities", return_value=empty),
			patch.object(web_workspace.sales_workspace, "get_capabilities", return_value=empty),
			patch.object(web_workspace.fabric_store_workspace, "get_capabilities", return_value=empty),
			patch.object(web_workspace.cutting_capabilities, "get_capabilities", return_value={}),
			patch.object(web_workspace, "_reports_section", return_value={"can_read": False}),
			patch.object(
				web_workspace.frappe, "has_permission",
				side_effect=lambda name, ptype, doc=None: name == "SD YRP Product Season" and ptype in granted,
			),
		):
			return web_workspace.get_capabilities()["sections"]

	def test_product_season_card_follows_product_season_permissions(self):
		self.assertEqual(self.sections({"read", "write", "create", "delete"}), {"product_seasons": {
			"label": "Product Season", "can_read": True, "can_write": True, "can_create": True, "can_delete": True,
		}})
		self.assertEqual(self.sections({"read"}), {"product_seasons": {
			"label": "Product Season", "can_read": True, "can_write": False, "can_create": False, "can_delete": False,
		}})
		self.assertEqual(self.sections({"create"}), {})
