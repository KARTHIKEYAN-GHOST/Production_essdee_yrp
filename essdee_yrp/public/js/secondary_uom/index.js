// Desk stock and Work Order editors with multi-UOM secondary quantities, replacing the base YRP ones.
import { createApp } from "vue";
import StockEntry from "./Stock/StockEntry.vue";
import StockUpdate from "./Stock/StockUpdate.vue";
import StockReconciliation from "./Stock/StockReconciliation.vue";
import WorkOrderItemEditor from "./WorkOrder/WorkOrderItemEditor.vue";
import CorrectionItemEditor from "./WorkOrder/CorrectionItemEditor.vue";

function editorWrapper(component, instanceKey) {
	return class {
		constructor(wrapper, options) {
			const $wrapper = $(wrapper);
			$('<div class="item frappe-control">').appendTo($wrapper);
			this.app = createApp(component, options || {});
			if (typeof SetVueGlobals === "function") SetVueGlobals(this.app);
			this[instanceKey] = this.app.mount($wrapper.get(0));
		}
		get_items() {
			return this[instanceKey].get_items();
		}
		load_data(data) {
			this[instanceKey].load_data(data);
		}
		update_status() {
			this[instanceKey].update_status();
		}
	};
}

frappe.provide("frappe.yrp.stock");
frappe.provide("frappe.yrp.work_order");
frappe.yrp.stock.StockEntryItem = editorWrapper(StockEntry, "stockEntry");
frappe.yrp.stock.StockUpdateItem = editorWrapper(StockUpdate, "stockUpdate");
frappe.yrp.stock.StockReconciliationItem = editorWrapper(StockReconciliation, "stockReconciliation");
frappe.yrp.work_order.ItemEditor = editorWrapper(WorkOrderItemEditor, "editor");
frappe.yrp.work_order.CorrectionItemEditor = editorWrapper(CorrectionItemEditor, "editor");
