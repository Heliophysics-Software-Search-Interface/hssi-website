"""
Serializers for Software-related models.

Includes the REST serializer for `Software`, with its user-friendly view and its
schema.org JSON-LD view. Touch this when changing what the software API or the
detail page's JSON-LD metadata outputs.
"""

from typing import Any, Iterable

from django.http import HttpRequest
from django.db.models import Model, Manager

from .util import HssiSerializer, serialize_obj_userfriendly
from ..organizations import Organization
from ..people import Person
from ..related import RelatedItem, RelatedItemType
from ..software import Software, VerifiedSoftware
from ..vocab import InstrObsType, InstrumentObservatory
from ..base import HssiModel
from ...util import is_bare_ror

URL_TERMSET_DATASOURCE = "https://github.com/Heliophysics-Software-Search-Interface/HSSI-vocab/blob/main/jsonld/DataSources.json"
"""
URL of the data sources term set, used as `inDefinedTermSet` for data source
keywords.
"""
URL_TERMSET_FILEFORMAT = "https://github.com/Heliophysics-Software-Search-Interface/HSSI-vocab/blob/main/jsonld/InputFileFormats.json"
"""
URL of the file formats term set, used for input and output format keywords.
"""
URL_TERMSET_PHENOMENA = "https://github.com/rmcgranaghan/Helio-KNOW/blob/main/data-models/hk_phenomenon.ttl"
"""URL of the phenomena term set, used for related phenomena keywords."""
URL_TERMSET_FUNCTIONCATEGORY = "https://github.com/Heliophysics-Software-Search-Interface/HSSI-vocab/blob/main/ttl/softwareFunctionality-v0.3.ttl"
"""
URL of the software functionality term set, used for functionality keywords.
"""
URL_TERMSET_REGIONS = "https://api.heliophysics.net/api/regions/"
"""URL of the regions API."""
NAME_UNKOWN = "UNKNOWN"
"""
`"UNKNOWN"`: placeholder name; related items with this name and no identifier
are left out of JSON-LD `mentions`.
"""

def serialize_with_relations(obj: Model) -> dict[str, Any]:
	"""Serialize a model instance with FK/M2M expanded via serializers or str()."""

	data: dict[str, Any] = {}
	for field in obj._meta.get_fields():
		if field.auto_created:
			continue
		if field.many_to_many and not field.concrete:
			continue
		if field.many_to_many:
			related = getattr(obj, field.name).all()
			data[field.name] = [serialize_obj_userfriendly(item) for item in related]
			continue
		if field.many_to_one:
			related = getattr(obj, field.name)
			data[field.name] = serialize_obj_userfriendly(related) if related else None
			continue
		data[field.name] = getattr(obj, field.name)
	return data

class SoftwareSerializer(HssiSerializer):
	"""Serializer for Software model data."""

	def to_representation_user(self, instance) -> dict[str, Any]:
		"""
		User friendly view for Software model - serialize all non-null 
		fields and resolve foreign relations.
		"""
		data: dict[str, Any] = super().to_representation_standard(instance)
		for key, _ in data.items():
			value = getattr(instance, key)
			if isinstance(value, Model):
				data[key] = serialize_obj_userfriendly(value)
			if isinstance(value, Manager):
				assert(isinstance(value, Manager))
				new_value = []
				for item in value.all():
					new_item = serialize_obj_userfriendly(item)
					new_value.append(new_item)
				data[key] = new_value

		return {
			key: val 
			for key, val in data.items()
			if val
		}

	def _as_list(self, items: Iterable[Any]) -> list[Any]:
		return [item for item in items if item is not None]

	def _maybe_single(self, items: list[Any]) -> Any:
		if not items:
			return None
		if len(items) == 1:
			return items[0]
		return items

	def _registry_property_id(self, identifier: str | None) -> str | None:
		if not identifier:
			return None
		if "orcid.org" in identifier:
			return "https://registry.identifiers.org/registry/orcid"
		if "ror.org" in identifier:
			return "https://registry.identifiers.org/registry/ror"
		if "doi.org" in identifier:
			return "https://registry.identifiers.org/registry/doi"
		return None

	def _registry_value(self, identifier: str | None) -> str | None:
		if not identifier:
			return None
		if "orcid.org/" in identifier:
			return f"orcid:{identifier.split('orcid.org/')[-1]}"
		if "ror.org/" in identifier:
			return f"ror:{identifier.split('ror.org/')[-1]}"
		if "doi.org/" in identifier:
			return f"doi:{identifier.split('doi.org/')[-1]}"
		return identifier

	def _property_value(
		self,
		identifier: str | None, 
		name: str | None = None
	) -> dict[str, Any] | None:
		if not identifier:
			return None
		value = self._registry_value(identifier)
		property_id = self._registry_property_id(identifier)
		data: dict[str, Any] = {
			"@id": identifier,
			"@type": "PropertyValue",
			"url": identifier,
		}
		if property_id:
			data["propertyID"] = property_id
		if value:
			data["value"] = value
		#if name:
		#	data["name"] = name
		return data

	def _organization_jsonld(self, org: Organization | None) -> dict[str, Any] | None:
		if org is None:
			return None
		data: dict[str, Any] = {
			"@id": None,
			"@type": "Organization",
			"name": org.name,
		}
		if org.identifier and not is_bare_ror(org.identifier):
			data["@id"] = org.identifier
			data["identifier"] = (
				self._property_value(org.identifier)
				if self._registry_property_id(org.identifier) else org.identifier
			)
		if org.website:
			data["url"] = org.website
		data = { key: value for key, value in data.items() if value is not None }
		return data

	def _person_is_org(self, person: Person) -> bool:
		return bool(person.identifier and "ror.org" in person.identifier)

	def _person_jsonld(self, person: Person) -> dict[str, Any]:
		affiliations = self._as_list(
			self._organization_jsonld(org) for org in person.affiliation.all()
		)
		if self._person_is_org(person):
			data: dict[str, Any] = {
				"@id": None,
				"@type": "Organization",
				"name": person.fullName,
			}
			if person.identifier and not is_bare_ror(person.identifier):
				data["@id"] = person.identifier
				data["identifier"] = self._property_value(person.identifier)
			if affiliations:
				data["parentOrganization"] = self._maybe_single(affiliations)
			return { key: value for key, value in data.items() if value is not None }

		data: dict[str, Any] = {
			"@id": None,
			"@type": "Person",
			"givenName": person.given_name,
			"familyName": person.family_name,
		}
		if person.identifier and not is_bare_ror(person.identifier):
			data["@id"] = person.identifier
			data["identifier"] = self._property_value(person.identifier)
		if affiliations:
			data["affiliation"] = self._maybe_single(affiliations)
		return { key: value for key, value in data.items() if value is not None }

	def _author_list(self, instance: Software) -> dict[str, Any] | None:
		authors = self._as_list(
			self._person_jsonld(person) for person in instance.authors.all()
		)
		if not authors:
			return None
		return {"@list": authors}

	def _functionality_categories(self, instance: Software) -> tuple[list[str], list[str]]:
		categories: set[str] = set()
		subcategories: list[str] = []
		for func in instance.software_functionality.all():
			if not func.parent_nodes.exists():
				categories.add(func.name)
				continue
			subcategories.append(func.get_full_name())
			for parent in func.parent_nodes.all():
				categories.add(parent.name)
		return sorted(categories), subcategories

	def _defined_term(
		self, 
		name: str, 
		description: str | None = None, 
		in_set: str | None = None
	) -> dict[str, Any] | str:
		if not description and not in_set: return name
		data: dict[str, Any] = {
			"@type": "DefinedTerm",
			"name": name,
		}
		if description:
			data["description"] = description
		if in_set:
			data["inDefinedTermSet"] = in_set
		return data

	def _mentions_instrument(self, item: InstrumentObservatory, description: str) -> dict[str, Any]:
		if not item.identifier and item.name == NAME_UNKOWN:
			return None
		if item.type == InstrObsType.OBSERVATORY:
			item_type = ["ResearchProject", "prov:Entity", "sosa:Platform"]
		else:
			item_type = ["IndividualProduct", "prov:Entity", "sosa:System"]
		data: dict[str, Any] = {
			"@id": None,
			"@type": item_type,
			"description": description,
		}
		if item.name != NAME_UNKOWN:
			data["name"] = item.name
		if item.identifier:
			data["@id"] = item.identifier
			data["url"] = item.identifier
			if item.identifier.startswith("spase://"):
				data["identifier"] = {
					"@type": "PropertyValue",
					"propertyID": "SPASE Resource ID",
					"value": item.identifier,
				}
		return data

	def _mentions_related(self, item: RelatedItem, description: str) -> dict[str, Any] | None:
		if not item.identifier and item.name == NAME_UNKOWN:
			return None
		type_map = {
			RelatedItemType.SOFTWARE: "SoftwareSourceCode",
			RelatedItemType.DATASET: "Dataset",
			RelatedItemType.PUBLICATION: "ScholarlyArticle",
		}
		data: dict[str, Any] = {
			"@id": None,
			"@type": type_map.get(item.type, "CreativeWork"),
			"description": 
				description 
					if not item.type == RelatedItemType.DATASET else 
				"Dataset related to the software described as indicated in the HSSI metadata.",
		}
		if item.name != NAME_UNKOWN:
			data["name"] = item.name
		if item.identifier:
			data["@id"] = item.identifier
			data["url"] = item.identifier
		else:
			data["disambiguatingDescription"] = item.name
		return data

	def _reference_publication(self, item: RelatedItem | None) -> dict[str, Any] | None:
		if not item:
			return None
		if not item.identifier:
			return None
		data: dict[str, Any] = {
			"@id": item.identifier,
			"@type": "ScholarlyWork",
		}
		return data

	def _subject_of(self, instance: Software, json_id: str) -> dict[str, Any]:
		content_url = None
		request: HttpRequest | None = self.context.get("request")
		if request:
			content_url = request.build_absolute_uri(instance.get_absolute_url())
		else:
			content_url = instance.get_absolute_url()
		# Key the URL on the slug, falling back to the UUID, as Software.get_absolute_url does.
		verified = VerifiedSoftware.objects.filter(pk=instance.pk).only("slug").first()
		slug = verified.slug if verified and verified.slug else instance.id
		data: dict[str, Any] = {
			"@id": f"https://hssi.hsdcloud.org/api/view/software/{slug}/?view=jsonld",
			"@type": ["CreativeWork", "dcat:CatalogRecord"],
			"about": json_id,
			"dateModified": None,
			"description": "HSSI metadata describing the indicated software",
			"encodingFormat": "application/ld+json",
			"name": "HSSI metadata",
		}
		latest_submission = (
			instance.submission_info.filter(submission_date__isnull=False)
				.order_by("submission_date")
				.last()
		)
		data["dateModified"] = instance.date_modified or (
			latest_submission.submission_date if latest_submission else None
		)
		return { key: value for key, value in data.items() if value is not None }

	def to_representation_jsonld(self, instance: Software) -> dict[str, Any]:
		"""
		The software as a schema.org `SoftwareSourceCode`/`SoftwareApplication`
		JSON-LD document, with authors, keywords, mentions, funding, license,
		identifiers and a `subjectOf` catalog record; empty values are dropped.
		Funders without a recorded award appear as funder-only grants under
		`funding`, and free-text keywords that duplicate a controlled term are
		left out.
		"""

		authors = self._author_list(instance)
		categories, subcategories = self._functionality_categories(instance)
		latest_version = instance.latest_version()

		keywords: list[dict[str, Any]] = []
		keywords += [
			self._defined_term(item.name, "dataSources", URL_TERMSET_DATASOURCE)
			for item in instance.data_sources.all()
		]
		keywords += [
			self._defined_term(item.name, "inputFormats", URL_TERMSET_FILEFORMAT)
			for item in instance.input_formats.all()
		]
		keywords += [
			self._defined_term(item.name, "outputFormats", URL_TERMSET_FILEFORMAT)
			for item in instance.output_formats.all()
		]
		keywords += [
			self._defined_term(item.name, "relatedPhenomena", URL_TERMSET_PHENOMENA)
			for item in instance.related_phenomena.all()
		]
		keywords += [
			self._defined_term(item.get_full_name(), "softwareFunctionality", URL_TERMSET_FUNCTIONCATEGORY)
			for item in instance.software_functionality.all()
		]
		controlled_names = {term["name"].lower() for term in keywords}
		keywords += [
			self._defined_term(item.name) for item in instance.keywords.all()
			if item.name.lower() not in controlled_names
		]

		mentions: list[dict[str, Any]] = []
		mentions += [
			self._mentions_instrument(item, "relatedInstruments")
			for item in instance.related_instruments.all()
		]
		mentions += [
			self._mentions_instrument(item, "relatedObservatories")
			for item in instance.related_observatories.all()
		]
		mentions += [
			self._mentions_related(item, "relatedPublications")
			for item in instance.related_publications.all()
		]
		mentions += [
			self._mentions_related(item, "relatedDatasets")
			for item in instance.related_datasets.all()
		]
		mentions += [
			self._mentions_related(item, "relatedSoftware")
			for item in instance.related_software.all()
		]
		mentions += [
			self._mentions_related(item, "interoperableSoftware")
			for item in instance.interoperable_software.all()
		]
		mentions = [item for item in mentions if item is not None]

		operating_systems = [item.name for item in instance.operating_system.all()]
		programming_languages = [str(item) for item in instance.programming_language.all()]
		processor_requirements = [item.name for item in instance.cpu_architecture.all()]

		spatial_coverage = [
			{
				"@type": ["Place", "DefinedTerm"],
				"name": item.name,
				"description": "RelatedRegion",
				"inDefinedTermSet": 
					"https://github.com/rmcgranaghan/" + 
					"Helio-KNOW/blob/main/data-models/hk_region.ttl",
			}
			for item in instance.related_region.all()
		]

		funding_items: list[dict[str, Any]] = []
		award_funder_ids = set()
		for award in instance.award.order_by("name", "identifier"):
			funding_item: dict[str, Any] = {}
			funding_item["@type"] = "MonetaryGrant"
			funding_item["name"] = award.name
			if award.funder:
				funding_item["funder"] = self._organization_jsonld(award.funder)
				award_funder_ids.add(award.funder_id)
			if award.identifier:
				funding_item["identifier"] = award.identifier
			funding_items.append(funding_item)

		# Funders with no recorded award get a grant that holds only the funder.
		funding_items += [
			{"@type": "MonetaryGrant", "funder": self._organization_jsonld(funder)}
			for funder in instance.funder.all()
			if funder.pk not in award_funder_ids
		]

		json_id = instance.persistent_identifier
		if not json_id:
			if latest_version and latest_version.version_pid:
				json_id = latest_version.version_pid.strip()
			if not json_id: json_id = instance.code_repository_url

		json_pub = self._organization_jsonld(instance.publisher)
		print(instance.publisher)
		if json_pub:
			json_pub_ident: str = json_pub.get("@id")
			if json_pub_ident:
				json_pub_ident = json_pub_ident.lower()
				if not (
						"doi.org" in json_pub_ident or 
						"ror.org" in json_pub_ident or 
						"orcid.org" in json_pub_ident or
						"zenodo.org" in json_pub_ident
					):
					json_pub = None
			else: json_pub = None

		request: HttpRequest | None = self.context.get("request")
		content_url = ""
		if request:
			content_url = request.build_absolute_uri(instance.get_absolute_url())
		
		json_identifiers = []
		json_identifier = self._property_value(
			instance.persistent_identifier,
			name=(
				f"DOI: {instance.persistent_identifier.split('doi.org/')[-1]}"
				if instance.persistent_identifier and "doi.org/" in instance.persistent_identifier
				else None
			),
		)
		if json_identifier:
			# Crawlers break when an identifier's @id repeats the top-level @id
			# (ESIP), so top-level identifiers never carry one.
			json_identifier.pop("@id", None)
			json_identifiers.append(json_identifier)
		json_identifiers.append({
			"@type": "PropertyValue",
        	"propertyID": "HSSI",
        	"url": content_url,
        	"value": instance.software_name
		})

		descriptions = [
			desc for desc in [instance.concise_description, instance.description] if desc
		]

		data: dict[str, Any] = {
			"@id": json_id,
			"@type": ["SoftwareSourceCode", "SoftwareApplication"],
			"@context": {
				"@vocab": "https://schema.org/",
				"prov": "http://www.w3.org/ns/prov#",
				"sosa": "https://w3c.github.io/sdw-sosa-ssn/ssn/#SOSA",
				"codemeta": "https://github.com/codemeta/codemeta/blob/master/codemeta.jsonld",
		        "dcat": "http://www.w3.org/ns/dcat#",
			},
			"applicationCategory": categories,
			"applicationSubCategory": subcategories,
			"author": authors,
			"codemeta:buildInstructions": instance.documentation,
			"codemeta:developmentStatus": (
				instance.development_status.name
				if instance.development_status else None
			),
			"codemeta:referencePublication": self._reference_publication(instance.reference_publication),
			"codeRepository": instance.code_repository_url,
			"creativeWorkStatus": (
				{
					"@id": instance.development_status.identifier,
					"@type": "DefinedTerm",
					"name": instance.development_status.name,
					"description": instance.development_status.definition,
					"inDefinedTermSet": "https://www.repostatus.org",
					"image": instance.development_status.image or None,
				}
				if instance.development_status else None
			),
			"datePublished": instance.publication_date,
			"description": descriptions,
			"funding": funding_items or None,
			"identifier": json_identifiers,
			"image": instance.logo,
			"keywords": keywords or None,
			"license": (
				{
					"@id": instance.license.url,
					"@type": "CreativeWork",
					"name": instance.license.name,
					"url": instance.license.url,
				}
				if instance.license and instance.license.url else None
			),
			"mentions": mentions or None,
			"name": instance.software_name,
			"operatingSystem": self._maybe_single(operating_systems),
			"processorRequirements": self._maybe_single(processor_requirements),
			"programmingLanguage": self._maybe_single(programming_languages),
			"publisher": json_pub,
			"softwareVersion": latest_version.number if latest_version else None,
			"spatialCoverage": spatial_coverage or None,
			"subjectOf": self._subject_of(instance, json_id),
			"url": json_id,
			"version": latest_version.number if latest_version else None,
			"offers": {
  				"@type": "Offer",
  				"price": 0,
        		"priceCurrency": "USD",
	      	},
		}

		return {
			key: value
			for key, value in data.items()
			if value
		}

	class Meta(HssiSerializer.Meta):
		model = Software
		fields = "__all__"
