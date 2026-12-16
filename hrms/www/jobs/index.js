$(() => {
	const form = document.getElementById("careers-filters");
	if (!form) return;

	form.addEventListener("formdata", (e) => {
		for (const [key, value] of [...e.formData]) {
			if (!value) e.formData.delete(key);
		}
	});

	form.querySelectorAll("select").forEach((select) =>
		select.addEventListener("change", () => form.requestSubmit()),
	);

	const search_box = form.querySelector("#search-box");
	search_box.addEventListener("search", () => form.requestSubmit());

	// the roles follow the search box once the visitor pauses typing
	let search_request;
	const search_on_pause = frappe.utils.debounce(show_search_results, 300);
	search_box.addEventListener("input", search_on_pause);
	form.addEventListener("submit", () => search_on_pause.cancel());

	// phones keep the native picker
	if (window.matchMedia("(hover: hover) and (pointer: fine)").matches) {
		form.querySelectorAll("select").forEach(show_as_dropdown);
	}

	form.querySelector("#sort").addEventListener("click", () => {
		const sort = form.querySelector("input[name=sort]");
		sort.disabled = !sort.disabled;
		form.requestSubmit();
	});

	set_view(document.documentElement.dataset.careersView || "cards");
	form.querySelectorAll("[data-view]").forEach((button) =>
		button.addEventListener("click", () => {
			set_view(button.dataset.view);
			try {
				localStorage.setItem("careers-view", button.dataset.view);
			} catch (e) {}
		}),
	);

	// the server renders each button's page, so a bad ?page= in the link cannot throw them off.
	// Listened to on the document: a search replaces the buttons.
	document.addEventListener("click", (e) => {
		const button = e.target.closest(".careers-pagination [data-page]");
		if (button) go_to_page(button.dataset.page);
	});

	async function show_search_results() {
		search_request?.abort();
		search_request = new AbortController();
		// no page: a new search starts from the first page
		const params = new URLSearchParams(new FormData(form)).toString();
		const url = params ? "/jobs?" + params : "/jobs";

		let response, html;
		try {
			response = await fetch(url, { signal: search_request.signal });
			html = await response.text();
		} catch (e) {
			return; // a newer search took over, or the network failed; Enter still works
		}
		const page = new DOMParser().parseFromString(html, "text/html");
		const results = page.getElementById("careers-results");
		if (!response.ok || !results) {
			location.href = url;
			return;
		}

		document.getElementById("careers-results").replaceWith(results);
		form.querySelector("[name=clear-filters]")?.remove();
		const clear_filters = page.querySelector("#careers-filters [name=clear-filters]");
		if (clear_filters) form.querySelector(".careers-views").before(clear_filters);
		history.replaceState(null, "", url);
	}

	function show_as_dropdown(select) {
		const button = document.createElement("button");
		button.type = "button";
		button.className = "careers-control";
		button.textContent = select.selectedOptions[0].label;
		select.hidden = true;
		select.after(button);

		new frappe.ui.Dropdown({
			trigger: button,
			options: [...select.options].map((option) => ({
				label: option.label,
				selected: option.selected,
				onclick: () => {
					select.value = option.value;
					form.requestSubmit();
				},
			})),
		});
	}

	function set_view(view) {
		document.documentElement.dataset.careersView = view;
		form.querySelectorAll("[data-view]").forEach((button) => {
			const active = button.dataset.view === view;
			button.dataset.state = active ? "active" : "inactive";
			button.setAttribute("aria-checked", active);
		});
	}

	function go_to_page(page) {
		const params = new URLSearchParams(location.search);
		params.set("page", page);
		location.href = "/jobs?" + params.toString();
	}
});
