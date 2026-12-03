from django.db import migrations, models
from django.db.models import Q

ROR = r"^https?://(www\.)?ror\.org(/|$)"
BARE_ROR = r"^https?://(www\.)?ror\.org/*$"


def flag_ror_authors(apps, schema_editor):
	"""
	Flags every person with a ROR identifier, and drops the bare ROR link from
	the ones it only marked as organizations.
	"""
	Person = apps.get_model("website", "Person")
	Person.objects.filter(identifier__iregex=ROR).update(is_organization=True)
	Person.objects.filter(identifier__iregex=BARE_ROR).update(identifier=None)


def restore_bare_ror(apps, schema_editor):
	"""Gives the bare ROR link back to organizations with no identifier."""
	Person = apps.get_model("website", "Person")
	Person.objects.filter(is_organization=True).filter(
		Q(identifier__isnull=True) | Q(identifier="")
	).update(identifier="https://ror.org/")


class Migration(migrations.Migration):

	dependencies = [
		('website', '0020_software_date_modified'),
	]

	operations = [
		migrations.AddField(
			model_name='person',
			name='is_organization',
			field=models.BooleanField(db_default=False, default=False),
		),
		migrations.RunPython(flag_ror_authors, restore_bare_ror),
	]
