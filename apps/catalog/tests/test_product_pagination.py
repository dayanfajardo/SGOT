import re
from html import unescape
from urllib.parse import parse_qs

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.test import RequestFactory, SimpleTestCase, TestCase
from django.urls import reverse

from apps.catalog.models import Product, ProductCategory
from apps.common.pagination import paginate_queryset

User = get_user_model()


def page_hrefs(response):
    html = unescape(response.content.decode())
    return re.findall(r'href="(\?[^"]*)"', html)


class PaginationHelperTests(SimpleTestCase):
    def test_elides_pages_far_from_the_current_one(self):
        request = RequestFactory().get("/", {"page": "7"})

        page, elided = paginate_queryset(request, list(range(310)))
        labels = [
            "…" if item["is_ellipsis"] else item["number"] for item in elided
        ]

        self.assertEqual(page.number, 7)
        self.assertEqual(labels, [1, "…", 5, 6, 7, 8, 9, "…", 31])

    def test_invalid_page_resolves_without_error(self):
        items = list(range(25))

        text_page, _ = paginate_queryset(
            RequestFactory().get("/", {"page": "abc"}),
            items,
        )
        last_page, _ = paginate_queryset(
            RequestFactory().get("/", {"page": "99"}),
            items,
        )
        zero_page, _ = paginate_queryset(
            RequestFactory().get("/", {"page": "0"}),
            items,
        )

        self.assertEqual(text_page.number, 1)
        self.assertEqual(list(text_page), items[:10])
        self.assertEqual(last_page.number, 3)
        self.assertEqual(list(last_page), items[20:])
        self.assertEqual(zero_page.number, 3)


class ProductPaginationTests(TestCase):
    def setUp(self):
        self.url = reverse("catalog:product_list")
        view_permission = Permission.objects.get(
            content_type__app_label="catalog",
            codename="view_product",
        )
        self.user = User.objects.create_user(
            username="catalogo.paginacion",
            email="catalogo.paginacion@example.com",
            password="pass",
        )
        self.user.user_permissions.add(view_permission)

        for index in range(1, 16):
            Product.objects.create(
                name=f"Camara {index:02d}",
                product_code=f"1-1-{index}",
                category=ProductCategory.CCTV,
                product_type=Product.ProductType.EQUIPMENT,
                unit=Product.Unit.UNIT,
            )
        for index in range(1, 11):
            Product.objects.create(
                name=f"Sensor {index:02d}",
                product_code=f"2-1-{index}",
                category=ProductCategory.INTRUSION,
                product_type=Product.ProductType.EQUIPMENT,
                unit=Product.Unit.UNIT,
            )

    def _get_list(self, params=None):
        self.client.force_login(self.user)
        return self.client.get(self.url, data=params or {})

    def _names(self, response):
        return [product.name for product in response.context["products"]]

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

    def test_page_one_shows_first_ten_products_in_queryset_order(self):
        response = self._get_list()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            self._names(response),
            [f"Camara {index:02d}" for index in range(1, 11)],
        )
        self.assertContains(response, "Mostrando 1–10 de 25 productos")
        self.assertContains(response, "Página 1 de 3")
        self.assertContains(response, 'aria-current="page"')
        self.assertContains(
            response,
            '<button type="button" class="sgot-page-link" disabled>Anterior</button>',
        )
        self.assertContains(response, "Siguiente")

    def test_page_two_shows_next_ten_products(self):
        response = self._get_list({"page": 2})

        self.assertEqual(
            self._names(response),
            [f"Camara {index:02d}" for index in range(11, 16)]
            + [f"Sensor {index:02d}" for index in range(1, 6)],
        )
        self.assertContains(response, "Mostrando 11–20 de 25 productos")
        self.assertContains(response, "Página 2 de 3")

    def test_page_three_shows_remaining_five_products(self):
        response = self._get_list({"page": 3})

        self.assertEqual(
            self._names(response),
            [f"Sensor {index:02d}" for index in range(6, 11)],
        )
        self.assertContains(response, "Mostrando 21–25 de 25 productos")
        self.assertContains(response, "Página 3 de 3")
        self.assertContains(
            response,
            '<button type="button" class="sgot-page-link" disabled>Siguiente</button>',
        )

    def test_search_is_kept_when_changing_page(self):
        response = self._get_list({"q": "camara", "page": 2})

        self.assertEqual(
            self._names(response),
            [f"Camara {index:02d}" for index in range(11, 16)],
        )
        self.assertNotContains(response, "Sensor")
        self.assertContains(response, "Mostrando 11–15 de 15 productos")
        self._assert_page_links(response, q="camara")

    def test_category_filter_is_kept_when_changing_page(self):
        response = self._get_list(
            {"category": ProductCategory.CCTV, "page": 2},
        )

        products = list(response.context["products"])
        self.assertEqual(len(products), 5)
        self.assertTrue(
            all(product.category == ProductCategory.CCTV for product in products)
        )
        self.assertEqual(
            self._names(response),
            [f"Camara {index:02d}" for index in range(11, 16)],
        )
        self._assert_page_links(response, category=ProductCategory.CCTV)

    def test_search_and_category_are_kept_together(self):
        response = self._get_list(
            {"q": "camara", "category": ProductCategory.CCTV, "page": 2},
        )

        self.assertEqual(len(list(response.context["products"])), 5)
        self._assert_page_links(
            response,
            q="camara",
            category=ProductCategory.CCTV,
        )

    def test_single_page_hides_paginator(self):
        response = self._get_list({"q": "Camara 01"})

        self.assertEqual(self._names(response), ["Camara 01"])
        self.assertNotContains(response, 'aria-label="Paginación"')
        self.assertContains(response, "Mostrando 1–1 de 1 productos")
        self.assertContains(response, "Página 1 de 1")

    def test_invalid_page_returns_200(self):
        for params in (
            {"page": "abc"},
            {"page": "0"},
            {"page": "99"},
            {"q": "camara", "page": "no-es-numero"},
        ):
            response = self._get_list(params)
            self.assertEqual(response.status_code, 200)

        self.assertEqual(self._get_list({"page": "abc"}).context["page_obj"].number, 1)
        self.assertEqual(self._get_list({"page": "99"}).context["page_obj"].number, 3)
        filtered = self._get_list({"q": "camara", "page": "no-es-numero"})
        self.assertEqual(filtered.context["page_obj"].number, 1)
        self.assertEqual(len(list(filtered.context["products"])), 10)
        self.assertNotContains(filtered, "Sensor")
