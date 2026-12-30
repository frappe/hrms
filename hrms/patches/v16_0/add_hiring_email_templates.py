from hrms.setup import (
	create_hiring_email_templates,
	set_hiring_email_template_defaults,
	setup_email_template_scopes,
)


def execute():
	setup_email_template_scopes()
	create_hiring_email_templates()
	set_hiring_email_template_defaults()
