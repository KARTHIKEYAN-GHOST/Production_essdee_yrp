frappe.ui.form.on("YRP Work Station", {
	refresh(frm) {
		render_hr_picker_panel(frm);
	},
	process_name(frm) {
		render_hr_picker_panel(frm);
	},
});

function render_hr_picker_panel(frm) {
	const target_field = frm.fields_dict.hr_branch;
	if (!target_field || !target_field.$wrapper) return;

	const section = target_field.$wrapper.closest(".form-section");
	if (!section.length) return;

	// Avoid duplicating container across refreshes
	section.find(".sd-hr-picker-banner").remove();

	// Only load HRMS picker on Stitching Work Stations (avoid unnecessary HR calls elsewhere)
	if ((frm.doc.process_name || "").trim() !== "Stitching") return;

	const $banner = $(`
		<div class="sd-hr-picker-banner" style="
			margin: 4px 0 14px;
			padding: 12px 14px;
			border-radius: 10px;
			border: 1px solid #E8E5DC;
			background: #FCFBF8;
			display: flex;
			flex-direction: column;
			gap: 10px;
		">
			<div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;">
				<div>
					<div style="font-size:11px;font-weight:700;letter-spacing:.06em;text-transform:uppercase;color:#9B4C32;">
						Live HRMS Picker (Stored in Data Fields)
					</div>
					<div class="sd-hr-picker-status" style="font-size:12px;color:#6E6A5F;">
						Loading Branches, Departments &amp; Supervisors from HRMS...
					</div>
				</div>
				<button type="button" class="btn btn-xs btn-default sd-hr-refresh-btn">
					Refresh from HRMS
				</button>
			</div>
			<div class="sd-hr-picker-grid" style="display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:10px;">
				<div>
					<label style="font-size:11px;font-weight:600;color:#57534A;margin-bottom:4px;display:block;">Pick HR Branch</label>
					<select class="form-control input-sm sd-hr-select-branch"><option value="">-- Select HR Branch --</option></select>
				</div>
				<div>
					<label style="font-size:11px;font-weight:600;color:#57534A;margin-bottom:4px;display:block;">Pick HR Department</label>
					<select class="form-control input-sm sd-hr-select-dept"><option value="">-- Select HR Department --</option></select>
				</div>
				<div>
					<label style="font-size:11px;font-weight:600;color:#57534A;margin-bottom:4px;display:block;">Pick Line Supervisor (HRMS)</label>
					<select class="form-control input-sm sd-hr-select-sup"><option value="">-- Select Supervisor --</option></select>
				</div>
			</div>
		</div>
	`);

	section.find(".section-body").prepend($banner);

	const populate = () => {
		$banner.find(".sd-hr-picker-status").text("Fetching live options from HRMS...");
		frappe.call({
			method: "essdee_yrp.ie.hr_client.get_hr_workstation_options",
			callback(r) {
				const data = r.message || {};
				const branches = data.branches || [];
				const depts = data.departments || [];
				const sups = data.supervisors || [];

				const $b = $banner.find(".sd-hr-select-branch").empty().append('<option value="">-- Select HR Branch --</option>');
				branches.forEach((b) => $b.append($("<option>").val(b).text(b)));
				if (frm.doc.hr_branch) {
					if (!branches.includes(frm.doc.hr_branch)) {
						$b.append($("<option>").val(frm.doc.hr_branch).text(`${frm.doc.hr_branch} (current)`));
					}
					$b.val(frm.doc.hr_branch);
				}

				const $d = $banner.find(".sd-hr-select-dept").empty().append('<option value="">-- Select HR Department --</option>');
				depts.forEach((d) => $d.append($("<option>").val(d).text(d)));
				if (frm.doc.hr_department) {
					if (!depts.includes(frm.doc.hr_department)) {
						$d.append($("<option>").val(frm.doc.hr_department).text(`${frm.doc.hr_department} (current)`));
					}
					$d.val(frm.doc.hr_department);
				}

				const $s = $banner.find(".sd-hr-select-sup").empty().append('<option value="">-- Select Supervisor --</option>');
				sups.forEach((s) => {
					const label = s.designation ? `${s.employee_name} (${s.designation})` : s.employee_name;
					$s.append($("<option>").val(s.employee_name).text(label));
				});
				if (frm.doc.supervisor) {
					if (!sups.some((x) => x.employee_name === frm.doc.supervisor)) {
						$s.append($("<option>").val(frm.doc.supervisor).text(`${frm.doc.supervisor} (current)`));
					}
					$s.val(frm.doc.supervisor);
				}

				$banner.find(".sd-hr-picker-status").text(
					`Connected to HRMS · ${branches.length} branches · ${depts.length} departments · ${sups.length} employees`
				);
			},
			error() {
				$banner.find(".sd-hr-picker-status").text(
					"HRMS unreachable right now — you can still view or save existing Data values."
				);
			},
		});
	};

	$banner.find(".sd-hr-select-branch").on("change", function () {
		frm.set_value("hr_branch", $(this).val() || "");
	});
	$banner.find(".sd-hr-select-dept").on("change", function () {
		frm.set_value("hr_department", $(this).val() || "");
	});
	$banner.find(".sd-hr-select-sup").on("change", function () {
		frm.set_value("supervisor", $(this).val() || "");
	});
	$banner.find(".sd-hr-refresh-btn").on("click", populate);

	// Make underlying Data fields read-only visually while picker drives them
	["hr_branch", "hr_department", "supervisor"].forEach((fn) => {
		if (frm.fields_dict[fn]) {
			frm.set_df_property(fn, "read_only", 1);
		}
	});

	populate();
}
