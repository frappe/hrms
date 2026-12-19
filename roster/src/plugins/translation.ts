let messages: Record<string, string> = {};

const loadTranslations = async () => {
	const url = new URL("/api/method/frappe.translate.get_boot_translations", location.origin);
	// cache busting, the server returns translations in the user's language
	url.searchParams.append("hash", String(Date.now()));

	try {
		const response = await fetch(url);
		const data = await response.json();
		messages = data?.message ?? {};
	} catch (error) {
		console.error("Failed to fetch translations:", error);
	}
};

const format = (text: string, args: (string | number)[]) =>
	text.replace(/\{(\d+)\}/g, (match, index) =>
		args[index] !== undefined ? String(args[index]) : match,
	);

export const __ = (text: string, replace?: (string | number)[], context?: string) => {
	if (!text || typeof text !== "string") return text;

	let translated = (context && messages[`${text}:${context}`]) || messages[text] || text;
	if (replace) translated = format(translated, replace);

	return translated;
};

export const translationPlugin = {
	isReady: loadTranslations,
	install(app: import("vue").App) {
		app.config.globalProperties.__ = __;
	},
};

declare module "vue" {
	interface ComponentCustomProperties {
		__: typeof __;
	}
}
