frappe.listview_settings["Employee Checkin"] = {
	add_fields: ["offshift"],
	get_indicator: function (doc) {
		if (doc.offshift) {
			return [__("Off-Shift"), "yellow", "offshift,=,1"];
		}
	},
	onload: function (listview) {
		listview.page.add_action_item(__("Fetch Shifts"), () => {
			const checkins = listview.get_checked_items().map((checkin) => checkin.name);
			frappe.call({
				method: "hrms.hr.doctype.employee_checkin.employee_checkin.bulk_fetch_shift",
				freeze: true,
				args: {
					checkins,
				},
			});
		});

		setup_checkin_action(listview);
	},
	before_render: function () {
		refresh_checkin_state(cur_list);
	},
	primary_action: async function () {
		const listview = cur_list;
		if (!listview?.checkin_employee) {
			return frappe.new_doc("Employee Checkin");
		}

		if (!listview.next_checkin) await refresh_checkin_state(listview);
		if (!listview.next_checkin) return show_checkin_state_error();

		start_checkin(listview, listview.next_checkin);
	},
};

function get_next_checkin(log_type) {
	if (log_type === "IN") {
		return {
			log_type: "IN",
			label: __("Check In"),
			working_label: __("Checking In..."),
			icon: "circle-arrow-right",
		};
	}

	if (log_type === "OUT") {
		return {
			log_type: "OUT",
			label: __("Check Out"),
			working_label: __("Checking Out..."),
			icon: "circle-arrow-left",
		};
	}
}

function show_checkin_state_error() {
	frappe.msgprint({
		message: __("Could not load your last check-in. Please try again."),
		title: __("Error"),
		indicator: "red",
	});
}

async function setup_checkin_action(listview) {
	const employee = await frappe.xcall("hrms.api.get_current_employee_info");
	if (!employee) return;

	if (frappe.perm.has_perm("Employee Checkin", 0, "create")) {
		listview.page.add_inner_button(__("Add Checkin for Another Employee"), () =>
			frappe.new_doc("Employee Checkin"),
		);
	}

	listview.checkin_employee = employee;
	const { allow_geolocation_tracking } = await frappe.xcall("hrms.api.get_hr_settings");
	listview.track_geolocation = allow_geolocation_tracking;
	listview.set_primary_action = () => {
		const next = listview.next_checkin;
		if (!next) return;

		const button = listview.page.btn_primary;
		if (listview.painted_checkin === next.log_type && !button.hasClass("hide")) return;
		listview.painted_checkin = next.log_type;

		listview.page.set_primary_action(
			next.label,
			() => {
				const checkin = start_checkin(listview, next);
				return listview.track_geolocation ? undefined : checkin;
			},
			next.icon,
			next.working_label,
		);
	};

	const default_no_result_message = listview.get_no_result_message.bind(listview);
	listview.get_no_result_message = () => {
		if (listview.filter_area?.get()?.length) {
			return default_no_result_message();
		}

		return frappe.ui.empty_state.html({
			icon: "clock",
			title: __("No check-ins yet"),
			description: __("Check in to create your first log."),
			actions: [
				{
					label: __("Check In"),
					icon: "circle-arrow-right",
					css_class: "btn-new-doc",
				},
			],
		});
	};

	await refresh_checkin_state(listview);
}

async function refresh_checkin_state(listview) {
	const employee = listview?.checkin_employee;
	if (!employee) return;

	let state;
	try {
		state = await frappe.xcall("hrms.api.get_checkin_state");
	} catch (error) {
		return;
	}

	listview.next_checkin = get_next_checkin(state.next_log_type);
	listview.set_primary_action();
	return state;
}

async function is_checkin_allowed(listview, next) {
	const state = await refresh_checkin_state(listview);
	if (!state) {
		show_checkin_state_error();
		return false;
	}
	if (state.next_log_type === next.log_type) return true;

	frappe.msgprint({
		message:
			state.next_log_type === "OUT"
				? __("You are already checked in. Tap Check Out.")
				: __("You are already checked out. Tap Check In."),
		title: __("Check-in updated"),
		indicator: "orange",
	});
	return false;
}

async function start_checkin(listview, next) {
	const time = frappe.datetime.now_datetime();

	if (!listview.track_geolocation) {
		return submit_checkin(listview, next, time);
	}

	let coordinates;
	let failure;
	frappe.dom.freeze(__("Fetching your geolocation") + "...");
	try {
		coordinates = await hrms.get_current_position();
		await frappe.require(["leaflet.bundle.js", "leaflet.bundle.css"]);
	} catch (error) {
		failure = error || {};
	} finally {
		frappe.dom.unfreeze();
	}

	if (failure) {
		return frappe.msgprint({
			message: hrms.get_geolocation_error_message(failure),
			title: __("Geolocation Error"),
			indicator: "red",
			primary_action: {
				label: __("Retry"),
				action: () => {
					frappe.hide_msgprint(true);
					start_checkin(listview, next);
				},
			},
		});
	}

	confirm_checkin_location(listview, next, time, coordinates);
}

function confirm_checkin_location(listview, next, time, coordinates) {
	const geojson = JSON.stringify({
		type: "FeatureCollection",
		features: [
			{
				type: "Feature",
				properties: {},
				geometry: {
					type: "Point",
					coordinates: [coordinates.longitude, coordinates.latitude],
				},
			},
		],
	});

	const dialog = new frappe.ui.Dialog({
		title: next.label,
		fields: [
			{
				fieldname: "time",
				label: __("Time"),
				fieldtype: "Datetime",
				read_only: 1,
				default: time,
			},
			{ fieldtype: "Section Break", hide_border: 1 },
			{
				fieldname: "latitude",
				label: __("Latitude"),
				fieldtype: "Float",
				precision: "7",
				read_only: 1,
				default: coordinates.latitude,
			},
			{ fieldtype: "Column Break" },
			{
				fieldname: "longitude",
				label: __("Longitude"),
				fieldtype: "Float",
				precision: "7",
				read_only: 1,
				default: coordinates.longitude,
			},
			{ fieldtype: "Section Break", hide_border: 1 },
			{
				fieldname: "geolocation",
				fieldtype: "Geolocation",
				default: geojson,
			},
		],
		primary_action_label: __("Confirm {0}", [next.label]),
		primary_action_loading_label: next.working_label,
		primary_action: async () => {
			const checkin = await submit_checkin(listview, next, time, coordinates);
			if (checkin || listview.next_checkin?.log_type !== next.log_type) dialog.hide();
		},
	});

	dialog.fields_dict.geolocation.disabled = 1;
	dialog.show();
}

async function submit_checkin(listview, next, time, coordinates) {
	if (listview.checkin_in_progress) return;
	listview.checkin_in_progress = true;

	try {
		if (!(await is_checkin_allowed(listview, next))) return;

		const checkin = await frappe.db.insert({
			doctype: "Employee Checkin",
			employee: listview.checkin_employee.name,
			log_type: next.log_type,
			time: time,
			...(coordinates || {}),
		});

		frappe.show_alert({
			message: checkin.offshift
				? __(
						"{0} recorded outside shift hours. It will not be considered for attendance.",
						[next.label],
				  )
				: __("{0} successful", [next.label]),
			indicator: checkin.offshift ? "orange" : "green",
		});

		await refresh_checkin_state(listview);
		await listview.refresh();

		return checkin;
	} catch (error) {
		return;
	} finally {
		listview.checkin_in_progress = false;
	}
}
