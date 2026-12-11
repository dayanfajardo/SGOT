import re
from datetime import date
from html import unescape
from urllib.parse import parse_qs

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.test import TestCase
from django.urls import reverse

from apps.accounts.constants import COMMERCIAL_GROUP, WAREHOUSE_GROUP
from apps.catalog.models import Technician, WorkType
from apps.customers.models import Customer
from apps.workorders.models import WorkOrder

User = get_user_model()


def page_hrefs(response):
    html = unescape(response.content.decode())
    return re.findall(r'href="(\?[^"]*)"', html)


class WorkOrderPaginationTests(TestCase):
    def setUp(self):
        self.url = reverse("workorders:workorder_list")
        view_permission = Permission.objects.get(
            content_type__app_label="workorders",
            codename="view_workorder",
        )
        self.warehouse_group, _ = Group.objects.get_or_create(name=WAREHOUSE_GROUP)
        self.commercial_group, _ = Group.objects.get_or_create(name=COMMERCIAL_GROUP)
        self.warehouse_group.permissions.add(view_permission)
        self.commercial_group.permissions.add(view_permission)

        self.viewer = self._create_user("almacen.paginacion", self.warehouse_group)
        self.commercial = self._create_user(
            "comercial.paginacion",
            self.commercial_group,
        )
        self.other_commercial = self._create_user(
            "comercial.otro.paginacion",
            self.commercial_group,
        )
        self.customer = Customer.objects.create(
            trade_name="Cliente Paginación",
            customer_code="PAG-100",
            code_system=Customer.CodeSystem.CENTURION,
        )
        self.work_type = WorkType.objects.create(name="Instalación paginación")
        self.technician = Technician.objects.create(
            first_name="Ana",
            last_name="Ríos",
            technician_type=Technician.TechnicianType.STAFF,
        )

        for index in range(1, 26):
            self._create_work_order(
                number=f"OT-{index:04d}",
                commercial=self.viewer,
                received_date=date(2026, 6, index),
            )

    def _create_user(self, username, group):
        user = User.objects.create_user(
            username=username,
            email=f"{username}@example.com",
            password="pass",
        )
        user.groups.add(group)
        return user

    def _create_work_order(self, *, number, commercial, received_date, status=None):
        return WorkOrder.objects.create(
            number=number,
            customer=self.customer,
            commercial=commercial,
            work_type=self.work_type,
            assigned_technician=self.technician,
            status=status or WorkOrder.Status.RECEIVED,
            received_date=received_date,
            created_by=commercial,
        )

    def _get_list(self, user, params=None):
        self.client.force_login(user)
        return self.client.get(self.url, data=params or {})

    def _numbers(self, response):
        return [order.number for order in response.context["work_orders"]]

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

    def test_pages_split_twenty_five_orders(self):
        page_one = self._get_list(self.viewer)
        page_two = self._get_list(self.viewer, {"page": 2})
        page_three = self._get_list(self.viewer, {"page": 3})

        self.assertEqual(
            self._numbers(page_one),
            [f"OT-{index:04d}" for index in range(25, 15, -1)],
        )
        self.assertEqual(
            self._numbers(page_two),
            [f"OT-{index:04d}" for index in range(15, 5, -1)],
        )
        self.assertEqual(
            self._numbers(page_three),
            [f"OT-{index:04d}" for index in range(5, 0, -1)],
        )
        self.assertContains(page_one, "Mostrando 1–10 de 25 órdenes")
        self.assertContains(page_one, "Página 1 de 3")
        self.assertContains(page_two, "Mostrando 11–20 de 25 órdenes")
        self.assertContains(page_three, "Mostrando 21–25 de 25 órdenes")
        self.assertContains(page_three, "Página 3 de 3")

    def test_commercial_sees_only_own_orders_on_every_page(self):
        for index in range(1, 26):
            self._create_work_order(
                number=f"OT-C-{index:04d}",
                commercial=self.commercial,
                received_date=date(2026, 7, index),
            )
        other_numbers = []
        for index in range(1, 6):
            order = self._create_work_order(
                number=f"OT-X-{index:04d}",
                commercial=self.other_commercial,
                received_date=date(2026, 7, 10 + index),
            )
            other_numbers.append(order.number)

        for page, count in ((1, 10), (2, 10), (3, 5)):
            response = self._get_list(
                self.commercial,
                {"page": page, "q": "OT"},
            )
            orders = list(response.context["work_orders"])
            self.assertEqual(len(orders), count)
            self.assertEqual(response.context["page_obj"].paginator.count, 25)
            self.assertTrue(
                all(order.commercial_id == self.commercial.id for order in orders)
            )
            for number in other_numbers:
                self.assertNotContains(response, number)
            self.assertNotContains(response, "OT-0001")

        page_two = self._get_list(self.commercial, {"page": 2, "q": "OT"})
        self._assert_page_links(page_two, q="OT")

    def test_filters_are_kept_when_changing_page(self):
        WorkOrder.objects.filter(
            number__in=[f"OT-{index:04d}" for index in range(1, 13)]
        ).update(status=WorkOrder.Status.IN_INSTALLATION)

        response = self._get_list(
            self.viewer,
            {"q": "OT-00", "status": WorkOrder.Status.RECEIVED, "page": 2},
        )

        orders = list(response.context["work_orders"])
        self.assertEqual(
            [order.number for order in orders],
            ["OT-0015", "OT-0014", "OT-0013"],
        )
        self.assertTrue(
            all(order.status == WorkOrder.Status.RECEIVED for order in orders)
        )
        self.assertContains(response, "Mostrando 11–13 de 13 órdenes")
        self._assert_page_links(
            response,
            q="OT-00",
            status=WorkOrder.Status.RECEIVED,
        )

    def test_invalid_page_returns_200(self):
        for params in (
            {"page": "abc"},
            {"page": "0"},
            {"page": "99"},
            {"status": WorkOrder.Status.RECEIVED, "page": "no-es-numero"},
        ):
            response = self._get_list(self.viewer, params)
            self.assertEqual(response.status_code, 200)

        self.assertEqual(
            self._get_list(self.viewer, {"page": "abc"}).context["page_obj"].number,
            1,
        )
        self.assertEqual(
            self._get_list(self.viewer, {"page": "99"}).context["page_obj"].number,
            3,
        )
        commercial_response = self._get_list(self.commercial, {"page": "99"})
        self.assertEqual(commercial_response.status_code, 200)
        self.assertEqual(list(commercial_response.context["work_orders"]), [])
