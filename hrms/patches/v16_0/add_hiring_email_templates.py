from hrms.setup import create_hiring_email_templates, setup_email_template_scopes


def execute():
	setup_email_template_scopes()
	create_hiring_email_templates()
