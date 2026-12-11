import re
from html import unescape
from urllib.parse import parse_qs

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import TestCase
from django.urls import reverse

from apps.customers.models import Customer

User = get_user_model()


def page_hrefs(response):
    html = unescape(response.content.decode())
    return re.findall(r'href="(\?[^"]*)"', html)


class CustomerPaginationTests(TestCase):
    def setUp(self):
        self.url = reverse("customers:customer_list")
        view_permission = Permission.objects.get(
            content_type__app_label="customers",
            codename="view_customer",
        )
        self.user = User.objects.create_user(
            username="clientes.paginacion",
            email="clientes.paginacion@example.com",
            password="pass",
        )
        self.user.user_permissions.add(view_permission)

        for index in range(1, 16):
            Customer.objects.create(
                trade_name=f"Norte {index:02d}",
                customer_code=f"N-{index:04d}",
                code_system=Customer.CodeSystem.CENTURION,
            )
        for index in range(1, 11):
            Customer.objects.create(
                trade_name=f"Sur {index:02d}",
                customer_code=f"S-{index:04d}",
                code_system=Customer.CodeSystem.ARION,
            )

    def _get_list(self, params=None):
        self.client.force_login(self.user)
        return self.client.get(self.url, data=params or {})

    def _names(self, response):
        return [customer.trade_name for customer in response.context["customers"]]

    def _assert_page_links(self, response, **expected):
        hrefs = page_hrefs(response)
        self.assertTrue(hrefs)
        pages = set()
        for href in hrefs:
            params = parse_qs(href[1:])
            self.assertEqual(len(params.get("page", [])), 1)
            pages.add(int(params["page"][0]))
            for key, value in expected.items():
                self.assertEqual(params.get(key), [str(value)])
        page = response.context["page_obj"]
        if page.has_previous():
            self.assertIn(page.number - 1, pages)
        if page.has_next():
            self.assertIn(page.number + 1, pages)

    def test_pages_split_twenty_five_customers(self):
        page_one = self._get_list()
        page_two = self._get_list({"page": 2})
        page_three = self._get_list({"page": 3})

        self.assertEqual(
            self._names(page_one),
            [f"Norte {index:02d}" for index in range(1, 11)],
        )
        self.assertEqual(
            self._names(page_two),
            [f"Norte {index:02d}" for index in range(11, 16)]
            + [f"Sur {index:02d}" for index in range(1, 6)],
        )
        self.assertEqual(
            self._names(page_three),
            [f"Sur {index:02d}" for index in range(6, 11)],
        )
        self.assertContains(page_one, "Mostrando 1–10 de 25 clientes")
        self.assertContains(page_one, "Página 1 de 3")
        self.assertContains(page_two, "Mostrando 11–20 de 25 clientes")
        self.assertContains(page_three, "Mostrando 21–25 de 25 clientes")
        self.assertContains(page_three, "Página 3 de 3")

    def test_search_is_kept_when_changing_page(self):
        response = self._get_list({"q": "norte", "page": 2})

        self.assertEqual(
            self._names(response),
            [f"Norte {index:02d}" for index in range(11, 16)],
        )
        self.assertNotContains(response, "Sur")
        self.assertContains(response, "Mostrando 11–15 de 15 clientes")
        self._assert_page_links(response, q="norte")

    def test_code_system_filter_is_kept_when_changing_page(self):
        response = self._get_list(
            {"code_system": Customer.CodeSystem.CENTURION, "page": 2},
        )

        customers = list(response.context["customers"])
        self.assertEqual(len(customers), 5)
        self.assertTrue(
            all(
                customer.code_system == Customer.CodeSystem.CENTURION
                for customer in customers
            )
        )
        self._assert_page_links(
            response,
            code_system=Customer.CodeSystem.CENTURION,
        )

    def test_single_page_hides_paginator(self):
        response = self._get_list({"q": "Norte 01"})

        self.assertEqual(self._names(response), ["Norte 01"])
        self.assertNotContains(response, 'aria-label="Paginación"')
        self.assertContains(response, "Mostrando 1–1 de 1 clientes")

    def test_invalid_page_returns_200(self):
        for params in (
            {"page": "abc"},
            {"page": "0"},
            {"page": "99"},
            {"q": "norte", "page": "no-es-numero"},
        ):
            response = self._get_list(params)
            self.assertEqual(response.status_code, 200)

        self.assertEqual(self._get_list({"page": "abc"}).context["page_obj"].number, 1)
        self.assertEqual(self._get_list({"page": "99"}).context["page_obj"].number, 3)
        filtered = self._get_list({"q": "norte", "page": "no-es-numero"})
        self.assertEqual(filtered.context["page_obj"].number, 1)
        self.assertEqual(len(list(filtered.context["customers"])), 10)
        self.assertNotContains(filtered, "Sur")
