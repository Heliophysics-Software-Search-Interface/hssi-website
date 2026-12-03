import datetime
import json
import re
import uuid

from django.urls import reverse
from django.test import SimpleTestCase, TestCase
from django.utils import timezone

from .models import (
	Award,
	CpuArchitecture,
	DataInput,
	FunctionCategory,
	Keyword,
	License,
	Organization,
	Person,
	ProgrammingLanguage,
	Region,
	Software,
	SoftwareVersion,
	SubmissionInfo,
	VerifiedSoftware,
)
from .util import build_software_filter_query, shorten_software_filter_value

FILTER_CASES = [
	("data_sources",           DataInput,            "a1f8de3a-1bde-4995-94e5-e88e841a62a6", "ofjeOhvds"),
	("related_region",         Region,               "b450b02c-ac3e-466e-b3a1-70040b169562", "tFCwLKwr"),
	("programming_language",   ProgrammingLanguage,  "1b6ddaa6-6885-46b3-b59a-ea119e61bd74", "G23apmip"),
	("software_functionality", FunctionCategory,     "332b6567-bdd1-4132-a0c5-532e78b5538c", "MytlZ73f"),
]


class HomepageResultSortingTests(TestCase):
	@classmethod
	def setUpTestData(cls):
		cls.alpha = Software.objects.create(
			software_name="Alpha", publication_date=datetime.date(2020, 1, 1)
		)
		cls.beta = Software.objects.create(
			software_name="beta", publication_date=datetime.date(2024, 1, 1)
		)
		cls.zulu = Software.objects.create(software_name="Zulu")
		for software in (cls.alpha, cls.beta, cls.zulu):
			VerifiedSoftware.create_verified(software)
		Software.objects.create(
			software_name="Hidden", publication_date=datetime.date(2026, 1, 1)
		)
		for software, year in ((cls.alpha, 2022), (cls.alpha, 2025), (cls.beta, 2023)):
			SubmissionInfo.objects.create(
				software=software,
				submission_date=timezone.make_aware(datetime.datetime(year, 1, 1)),
			)

	def get_page(self, sort, offset=0, limit=2):
		response = self.client.get(
			"/api/models/VerifiedSoftware/rows/all/",
			{"sort": sort, "offset": offset, "limit": limit},
		)
		self.assertEqual(response.status_code, 200)
		return response.json()

	def test_modified_date_sorts_full_catalog_before_paging(self):
		first = self.get_page("date")
		self.assertEqual(first["total"], 3)
		self.assertEqual([item["software_name"] for item in first["data"]], ["Alpha", "beta"])
		self.assertTrue(first["data"][0]["metadata_modified_date"].startswith("2025-01-01"))
		second = self.get_page("date", offset=2)
		self.assertEqual(second["data"][0]["software_name"], "Zulu")
		self.assertIsNone(second["data"][0]["metadata_modified_date"])

	def test_modified_date_prefers_the_stamp_over_submission_date(self):
		Software.objects.filter(pk=self.beta.pk).update(
			date_modified=timezone.make_aware(datetime.datetime(2026, 3, 1))
		)
		page = self.get_page("date")
		self.assertEqual([item["software_name"] for item in page["data"]], ["beta", "Alpha"])
		self.assertTrue(page["data"][0]["metadata_modified_date"].startswith("2026-03-01"))
		self.assertTrue(page["data"][1]["metadata_modified_date"].startswith("2025-01-01"))

	def test_created_date_uses_publication_date_and_name_is_alphabetical(self):
		self.assertEqual(
			[item["software_name"] for item in self.get_page("create")["data"]],
			["beta", "Alpha"],
		)
		self.assertEqual(
			[item["software_name"] for item in self.get_page("name")["data"]],
			["Alpha", "beta"],
		)

	def test_equal_dates_break_ties_by_name_across_pages(self):
		# pks run opposite to the names, so a pk tie-break would reverse them
		for uid, name in (
			("ffffffff-ffff-4fff-bfff-ffffffffffff", "Able"),
			("88888888-8888-4888-8888-888888888888", "baker"),
			("00000000-0000-4000-8000-000000000000", "Charlie"),
		):
			VerifiedSoftware.create_verified(Software.objects.create(
				id=uuid.UUID(uid),
				software_name=name,
				date_modified=timezone.make_aware(datetime.datetime(2030, 1, 1, 12, 0, 0)),
				publication_date=datetime.date(2030, 1, 1),
			))
		for sort in ("date", "create"):
			with self.subTest(sort=sort):
				names = [
					item["software_name"]
					for offset in (0, 2)
					for item in self.get_page(sort, offset=offset)["data"]
				]
				self.assertEqual(names[:3], ["Able", "baker", "Charlie"])


class SoftwareFilterEncodingTests(SimpleTestCase):
	def test_tokens_match_frontend_encoding(self):
		for field, _, uid_str, expected_token in FILTER_CASES:
			with self.subTest(field=field):
				self.assertEqual(
					shorten_software_filter_value(field, uuid.UUID(uid_str)),
					expected_token,
				)

	def test_homepage_filter_urls(self):
		for field, model_cls, uid_str, _ in FILTER_CASES:
			with self.subTest(model=model_cls.__name__):
				obj = model_cls(id=uuid.UUID(uid_str), name="test")
				self.assertEqual(
					obj.get_homepage_filter_url(),
					f"/?{build_software_filter_query(field, obj.id)}",
				)

	def test_keyword_homepage_filter_url_uses_field_search(self):
		keyword = Keyword(id=uuid.uuid4(), name="pyhc package")
		self.assertEqual(
			keyword.get_homepage_filter_url(),
			"/?q=keyword%3A%22pyhc+package%22",
		)


class SoftwareDetailKeywordLinkTests(TestCase):
	def test_keywords_link_to_homepage_field_search(self):
		software = Software.objects.create(software_name="Test Software")
		VerifiedSoftware.create_verified(software)
		software.keywords.add(Keyword.objects.create(name="pyhc package"))

		response = self.client.get(software.get_absolute_url())

		self.assertEqual(response.status_code, 200)
		self.assertContains(response, 'href="/?q=keyword%3A%22pyhc+package%22"')
		self.assertContains(response, 'title="View software filtered by pyhc package"')


class SoftwareFunctionalityOrderingTests(TestCase):
	def test_functionality_choice_labels_include_parent_once(self):
		data_visualization = FunctionCategory.objects.create(name="Data Visualization")
		spectrogram = FunctionCategory.objects.create(name="Spectrogram")
		mission_related = FunctionCategory.objects.create(name="Mission-related")
		analysis = FunctionCategory.objects.create(name="Analysis")

		data_visualization.children.add(spectrogram)
		mission_related.children.add(analysis)

		self.assertEqual(
			spectrogram.get_choice().name,
			"Data Visualization: Spectrogram",
		)
		self.assertEqual(
			analysis.get_choice().name,
			"Mission-related: Analysis",
		)

	def test_functionality_groups_stay_together_without_inserting_parents(self):
		names = [
			"Data Visualization",
			"Line Plots",
			"Spectrogram",
			"Models and Simulations",
			"Data Processing and Analysis",
			"Analysis",
		]
		categories = {
			name: FunctionCategory.objects.create(name=name)
			for name in names
		}
		categories["Data Visualization"].children.add(
			categories["Line Plots"], categories["Spectrogram"]
		)
		categories["Data Processing and Analysis"].children.add(categories["Analysis"])

		def ordered_names(selected: list[str]) -> list[str]:
			software = Software.objects.create(software_name="Test Software")
			software.software_functionality.set([categories[name] for name in selected])
			return [
				func.name
				for func in software.get_ordered_software_functionality()
			]

		self.assertEqual(
			ordered_names(
				[
					"Data Visualization",
					"Models and Simulations",
					"Data Processing and Analysis",
					"Analysis",
					"Line Plots",
					"Spectrogram",
				]
			),
			[
				"Data Visualization",
				"Line Plots",
				"Spectrogram",
				"Models and Simulations",
				"Data Processing and Analysis",
				"Analysis",
			],
		)
		self.assertEqual(
			ordered_names(["Line Plots", "Analysis"]),
			["Line Plots", "Analysis"],
		)


class SoftwareDetailJsonLdTests(TestCase):
	def _publish_software(self, **kwargs) -> Software:
		software = Software.objects.create(**kwargs)
		VerifiedSoftware.create_verified(software)
		return software

	def _jsonld_scripts(self, html: str) -> list[str]:
		return re.findall(
			r'<script type="application/ld\+json">(.*?)</script>',
			html,
			re.DOTALL,
		)

	def _jsonld(self, software: Software) -> dict:
		return self.client.get(f"/api/view/software/{software.pk}/?view=jsonld").json()

	def test_software_detail_embeds_jsonld_in_head(self):
		software = self._publish_software(
			software_name="Test Software",
			description="Software for testing JSON-LD landing page metadata.",
			code_repository_url="https://example.com/test-software",
			publication_date=datetime.date(2024, 1, 2),
		)
		version = SoftwareVersion.objects.create(
			number="1.0.0",
			release_date=datetime.date(2024, 2, 3),
			version_pid="https://doi.org/10.1234/test-software.v1",
		)
		software.version.add(version)

		uuid_url = reverse("website:software_detail", kwargs={"pk": software.pk})
		url = software.get_absolute_url()
		redirect_response = self.client.get(uuid_url)
		self.assertEqual(redirect_response.status_code, 302)
		self.assertEqual(redirect_response["Location"], url)

		response = self.client.get(url)

		self.assertEqual(response.status_code, 200)
		html = response.content.decode()
		scripts = self._jsonld_scripts(html)
		self.assertEqual(len(scripts), 1)
		self.assertLess(
			html.index('<script type="application/ld+json">'),
			html.index("</head>"),
		)

		data = json.loads(scripts[0])
		api_response = self.client.get(
			f"/api/view/software/{software.pk}/?view=jsonld"
		)
		self.assertEqual(api_response.status_code, 200)
		self.assertEqual(data, api_response.json())
		self.assertIn("@context", data)
		self.assertEqual(
			data["@type"],
			["SoftwareSourceCode", "SoftwareApplication"],
		)
		self.assertEqual(data["name"], "Test Software")
		self.assertEqual(
			data["description"][-1],
			"Software for testing JSON-LD landing page metadata.",
		)

	def test_software_detail_jsonld_escapes_script_breakout(self):
		description = (
			'Break </script><script>alert("x")</script> & keep <tag>'
		)
		software = self._publish_software(
			software_name="Escaping Test",
			description=description,
		)

		url = software.get_absolute_url()
		response = self.client.get(url)

		self.assertEqual(response.status_code, 200)
		html = response.content.decode()
		scripts = self._jsonld_scripts(html)
		self.assertEqual(len(scripts), 1)
		self.assertNotIn("</script>", scripts[0])
		self.assertNotIn("<tag>", scripts[0])
		self.assertIn("\\u003C/script\\u003E", scripts[0])
		self.assertIn("\\u0026", scripts[0])

		data = json.loads(scripts[0])
		self.assertEqual(data["description"][-1], description)

	def _assert_funding_jsonld(self, software, funding=None):
		for path in (
			software.get_absolute_url(),
			f"/api/view/software/{software.pk}/?view=jsonld",
			"/api/list/software/?view=jsonld",
		):
			with self.subTest(path=path):
				response = self.client.get(path)
				self.assertEqual(response.status_code, 200)
				if path == software.get_absolute_url():
					data = json.loads(self._jsonld_scripts(response.content.decode())[0])
				elif path == "/api/list/software/?view=jsonld":
					data = next(
						item for item in response.json()["data"]
						if item["name"] == software.software_name
					)
				else:
					data = response.json()
				self.assertNotIn("funder", data)
				if funding is None:
					self.assertNotIn("funding", data)
				else:
					self.assertEqual(data["funding"], funding)

	def test_software_detail_with_funders_and_no_awards(self):
		software = self._publish_software(software_name="Funder Only Software")
		software.funder.add(
			Organization.objects.create(name="NASA"),
			Organization.objects.create(name="NSF"),
		)

		self._assert_funding_jsonld(software, [
			{"@type": "MonetaryGrant", "funder": {"@type": "Organization", "name": "NASA"}},
			{"@type": "MonetaryGrant", "funder": {"@type": "Organization", "name": "NSF"}},
		])

	def test_software_with_award_lists_other_funders_as_funder_only_grants(self):
		software = self._publish_software(software_name="Awarded Software")
		numfocus = Organization.objects.create(
			name="NumFOCUS", website="https://numfocus.org/",
			identifier="https://ror.org/0196zs116",
		)
		software.award.add(Award.objects.create(
			name="Research Grant", funder=numfocus, identifier="GRANT-123",
		))
		software.funder.add(
			numfocus,
			*(Organization.objects.create(name=name) for name in (
				"European Space Agency", "Google", "NASA",
			)),
		)
		numfocus_jsonld = {
			"@id": numfocus.identifier,
			"@type": "Organization",
			"name": "NumFOCUS",
			"url": numfocus.website,
			"identifier": {
				"@id": numfocus.identifier,
				"@type": "PropertyValue",
				"url": numfocus.identifier,
				"propertyID": "https://registry.identifiers.org/registry/ror",
				"value": "ror:0196zs116",
			},
		}

		self._assert_funding_jsonld(software, [
			{
				"@type": "MonetaryGrant",
				"name": "Research Grant",
				"funder": numfocus_jsonld,
				"identifier": "GRANT-123",
			},
			*(
				{"@type": "MonetaryGrant", "funder": {"@type": "Organization", "name": name}}
				for name in ("European Space Agency", "Google", "NASA")
			),
		])

	def test_software_with_no_funding_omits_funder_and_funding(self):
		software = self._publish_software(software_name="Unfunded Software")
		self._assert_funding_jsonld(software)

	def test_software_with_award_only_preserves_grant_funder(self):
		software = self._publish_software(software_name="Award Only Software")
		numfocus = Organization.objects.create(name="NumFOCUS")
		software.award.add(Award.objects.create(name="Research Grant", funder=numfocus))
		self._assert_funding_jsonld(software, funding=[{
			"@type": "MonetaryGrant",
			"name": "Research Grant",
			"funder": {"@type": "Organization", "name": "NumFOCUS"},
		}])

	def test_software_funder_is_not_assigned_to_award_without_funder(self):
		software = self._publish_software(software_name="Unknown Award Funder")
		software.funder.add(Organization.objects.create(name="NASA"))
		software.award.add(Award.objects.create(name="Research Grant"))
		self._assert_funding_jsonld(software, [
			{"@type": "MonetaryGrant", "name": "Research Grant"},
			{"@type": "MonetaryGrant", "funder": {"@type": "Organization", "name": "NASA"}},
		])

	def test_software_list_jsonld_includes_entire_catalog_with_funder_only_record(self):
		"""One funder-only record must not take down the harvesters' full list."""
		self._publish_software(software_name="A Regular Software")
		funder_only = self._publish_software(software_name="B Funder Only Software")
		nasa = Organization.objects.create(name="NASA")
		funder_only.funder.add(nasa)
		awarded = self._publish_software(software_name="C Awarded Software")
		awarded.funder.add(nasa)
		awarded.award.add(Award.objects.create(name="Research Grant", funder=nasa))

		plain_response = self.client.get("/api/list/software/")
		self.assertEqual(plain_response.status_code, 200)
		response = self.client.get("/api/list/software/?view=jsonld")
		self.assertEqual(response.status_code, 200)
		data = response.json()["data"]
		self.assertEqual(
			[item["name"] for item in data],
			[item["name"] for item in plain_response.json()["data"]],
		)
		self.assertEqual(len(data), 3)
		self.assertEqual(data[1]["funding"], [
			{"@type": "MonetaryGrant", "funder": {"@type": "Organization", "name": "NASA"}},
		])
		self.assertEqual(
			[grant.get("name") for grant in data[2]["funding"]], ["Research Grant"],
		)

	def test_same_name_awards_are_ordered_by_award_number(self):
		software = self._publish_software(software_name="Many Awards")
		for identifier in ("B-2", "A-1"):
			software.award.add(Award.objects.create(name="Grant", identifier=identifier))
		self.assertEqual(
			[grant["identifier"] for grant in self._jsonld(software)["funding"]],
			["A-1", "B-2"],
		)

	def test_single_processor_requirement_is_not_a_list(self):
		software = self._publish_software(software_name="One CPU")
		software.cpu_architecture.add(CpuArchitecture.objects.create(name="CPU Independent"))
		self.assertEqual(self._jsonld(software)["processorRequirements"], "CPU Independent")

	def test_keywords_skip_free_text_repeats_of_controlled_terms(self):
		software = self._publish_software(software_name="Keyworded")
		software.data_sources.add(DataInput.objects.create(name="HAPI"))
		software.keywords.add(Keyword.objects.create(name="hapi"), Keyword.objects.create(name="aurora"))
		keywords = self._jsonld(software)["keywords"]
		self.assertEqual(
			[term if isinstance(term, str) else term["name"] for term in keywords],
			["HAPI", "aurora"],
		)

	def test_organization_identifier_outside_the_registries_is_plain(self):
		zenodo = Organization.objects.create(name="Zenodo", identifier="https://zenodo.org")
		software = self._publish_software(software_name="On Zenodo", publisher=zenodo)
		self.assertEqual(self._jsonld(software)["publisher"]["identifier"], "https://zenodo.org")

	def test_software_license_stays_out_of_subject_of(self):
		"""subjectOf is HSSI's metadata record, which the software's license doesn't cover."""
		bsd = License.objects.create(
			name="BSD-3-Clause", url="https://spdx.org/licenses/BSD-3-Clause.html",
		)
		software = self._publish_software(software_name="Licensed Software", license=bsd)
		data = self._jsonld(software)
		self.assertEqual(data["license"]["@id"], bsd.url)
		self.assertNotIn("license", data["subjectOf"])

	def test_top_level_identifiers_have_no_id(self):
		"""Crawlers break when an identifier's @id repeats the top-level @id (ESIP)."""
		doi = "https://doi.org/10.5281/zenodo.5377318"
		software = self._publish_software(
			software_name="Has DOI", persistent_identifier=doi,
		)
		data = self._jsonld(software)
		self.assertEqual(data["@id"], doi)
		self.assertEqual(data["identifier"][0], {
			"@type": "PropertyValue",
			"url": doi,
			"propertyID": "https://registry.identifiers.org/registry/doi",
			"value": "doi:10.5281/zenodo.5377318",
		})
		for identifier in data["identifier"]:
			self.assertNotIn("@id", identifier)

	def test_organization_author_with_bare_ror_link_has_no_identifier(self):
		"""
		A link to the ROR homepage marks an author as an organization without
		giving it a ROR ID, so it's emitted with no @id or identifier.
		"""
		cu_boulder = Organization.objects.create(
			name="University of Colorado Boulder",
			identifier="https://ror.org/02ttsq026",
		)
		amgeo = Person.objects.create(
			given_name="AMGeO", family_name="Collaboration",
			identifier="https://ror.org/",
		)
		amgeo.affiliation.add(cu_boulder)
		software = self._publish_software(software_name="AMGeO")
		software.authors.add(amgeo)

		self.assertEqual(self._jsonld(software)["author"]["@list"], [{
			"@type": "Organization",
			"name": "AMGeO Collaboration",
			"parentOrganization": {
				"@id": "https://ror.org/02ttsq026",
				"@type": "Organization",
				"name": "University of Colorado Boulder",
				"identifier": {
					"@id": "https://ror.org/02ttsq026",
					"@type": "PropertyValue",
					"url": "https://ror.org/02ttsq026",
					"propertyID": "https://registry.identifiers.org/registry/ror",
					"value": "ror:02ttsq026",
				},
			},
		}])

	def test_author_marked_as_organization_keeps_its_own_identifier(self):
		citation = "https://github.com/sunpy/sunpy/blob/main/CITATION.cff"
		software = self._publish_software(software_name="SunPy")
		software.authors.add(
			Person.objects.create(
				given_name="SunPy", family_name="Community",
				identifier=citation, is_organization=True,
			),
			Person.objects.create(given_name="Ada", family_name="Lovelace"),
		)
		community, ada = self._jsonld(software)["author"]["@list"]
		self.assertEqual(
			[community["@type"], community["name"], community["@id"]],
			["Organization", "SunPy Community", citation],
		)
		self.assertEqual(ada, {"@type": "Person", "givenName": "Ada", "familyName": "Lovelace"})

	def test_organization_author_without_given_name_has_no_leading_space(self):
		hao = Person.objects.create(
			family_name="NCAR High Altitude Observatory", identifier="https://ror.org/03773p874",
		)
		software = self._publish_software(software_name="TIEGCM")
		software.authors.add(hao)
		self.assertEqual(self._jsonld(software)["author"]["@list"][0]["name"], "NCAR High Altitude Observatory")


class SoftwareApiSlugLookupTests(TestCase):
	"""Slug-keyed lookups on /api/view/ and /api/data/ resolve or 404."""

	@classmethod
	def setUpTestData(cls):
		cls.software = Software.objects.create(
			software_name="PyMap3D",
			code_repository_url="https://example.com/pymap3d",
		)
		cls.verified = VerifiedSoftware.create_verified(cls.software)

	def test_slug_resolves_to_software(self):
		self.assertEqual(self.verified.slug, "pymap3d")
		response = self.client.get("/api/view/software/pymap3d/?view=jsonld")
		self.assertEqual(response.status_code, 200)
		self.assertEqual(response.json()["name"], "PyMap3D")

	def test_unknown_slug_returns_404(self):
		for path in (
			"/api/view/software/no-such-software/",
			"/api/view/software/no-such-software/?view=jsonld",
			"/api/data/software/no-such-software/",
		):
			with self.subTest(path=path):
				self.assertEqual(self.client.get(path).status_code, 404)

	def test_display_name_that_is_not_the_slug_returns_404(self):
		"""The list endpoint's display name is not a valid lookup key.

		Only the slug is. A caller substituting the name used to get a 500,
		which read as an outage rather than a wrong key.
		"""
		response = self.client.get("/api/view/software/PyMap3D/?view=jsonld")
		self.assertEqual(response.status_code, 404)

	def test_unpublished_software_is_not_reachable_by_slug(self):
		unpublished = Software.objects.create(software_name="Unpublished")
		response = self.client.get(f"/api/view/software/{unpublished.pk}/")
		self.assertEqual(response.status_code, 404)


class SoftwareApiViewParamTests(TestCase):
	"""The ?view= param on the detail endpoints validates instead of 500ing."""

	@classmethod
	def setUpTestData(cls):
		cls.software = Software.objects.create(software_name="View Param Test")
		VerifiedSoftware.create_verified(cls.software)

	def test_unsupported_view_value_returns_400(self):
		for path in (
			f"/api/view/software/{self.software.pk}/?view=json-ld",
			f"/api/view/software/view-param-test/?view=bogus",
			f"/api/data/software/{self.software.pk}/?view=json-ld",
		):
			with self.subTest(path=path):
				response = self.client.get(path)
				self.assertEqual(response.status_code, 400)
				self.assertIn("Unsupported view", str(response.json()))

	def test_valid_view_values_are_case_insensitive(self):
		for viewstr in ("jsonld", "JSONLD", "JsonLd", "standard", "user"):
			with self.subTest(view=viewstr):
				response = self.client.get(
					f"/api/view/software/{self.software.pk}/?view={viewstr}"
				)
				self.assertEqual(response.status_code, 200)
