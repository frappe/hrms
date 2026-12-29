import { defineConfig } from "vite";
import vue from "@vitejs/plugin-vue";
import fs from "fs";
import path from "path";

// https://vitejs.dev/config/
export default defineConfig({
	plugins: [vue()],
	server: {
		// site hostnames resolve to 127.0.0.1; vite's default `localhost` can bind only ::1 on macOS
		host: "127.0.0.1",
		// vite allows localhost, *.localhost and IP addresses by default
		allowedHosts: getSiteNames(),
		port: 8081,
		proxy: getProxyOptions(),
	},
	resolve: {
		alias: {
			"@": path.resolve(__dirname, "src"),
		},
	},
	build: {
		outDir: `../hrms/public/roster`,
		emptyOutDir: true,
		target: "es2015",
		commonjsOptions: {
			include: [/tailwind.config.js/, /node_modules/],
		},
	},
	optimizeDeps: {
		include: [
			"frappe-ui > feather-icons",
			"showdown",
			"tailwind.config.js",
			"engine.io-client",
		],
	},
});

function getProxyOptions() {
	const config = getCommonSiteConfig();
	const webserver_port = config ? config.webserver_port : 8000;
	if (!config) {
		console.log("No common_site_config.json found, using default port 8000");
	}
	return {
		"^/(app|login|api|assets|files|private)": {
			target: `http://127.0.0.1:${webserver_port}`,
			ws: true,
			router: function (req) {
				const site_name = req.headers.host.split(":")[0];
				console.log(`Proxying ${req.url} to ${site_name}:${webserver_port}`);
				return `http://${site_name}:${webserver_port}`;
			},
		},
	};
}

function getCommonSiteConfig() {
	const sitesPath = getSitesPath();
	const configPath = sitesPath && path.join(sitesPath, "common_site_config.json");
	return configPath && fs.existsSync(configPath)
		? JSON.parse(fs.readFileSync(configPath))
		: null;
}

function getSiteNames() {
	const sitesPath = getSitesPath();
	if (!sitesPath) return [];
	return fs
		.readdirSync(sitesPath)
		.filter((name) => fs.existsSync(path.join(sitesPath, name, "site_config.json")));
}

function getSitesPath() {
	let currentDir = path.resolve(".");
	// traverse up till we find frappe-bench with sites directory
	while (currentDir !== "/") {
		if (
			fs.existsSync(path.join(currentDir, "sites")) &&
			fs.existsSync(path.join(currentDir, "apps"))
		) {
			return path.join(currentDir, "sites");
		}
		currentDir = path.resolve(currentDir, "..");
	}
	return null;
}
