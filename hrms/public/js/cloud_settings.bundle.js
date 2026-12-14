import { openCloudSettings } from "@frappe/cloud-sdk";

frappe.provide("hrms.cloud_settings");

hrms.cloud_settings.open = (options = {}) =>
	openCloudSettings({ context: frappe.boot.cloud_settings, ...options });
