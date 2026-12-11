from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase
from openpyxl import Workbook

from apps.catalog.models import Product, ProductCategory

HEADERS = [
    "CODIGO_PRODUCTO",
    "PRODUCTO",
    "REFERENCIA",
    "CATEGORIA",
    "TIPO_PRODUCTO",
    "UNIDAD",
    "ACTIVO",
]


def _valid_row(**overrides):
    row = {
        "CODIGO_PRODUCTO": "2-1-239",
        "PRODUCTO": "TECLADO LED PARADOX",
        "REFERENCIA": "K636H",
        "CATEGORIA": "Intrusión",
        "TIPO_PRODUCTO": "EQUIPO",
        "UNIDAD": "UNIDAD",
        "ACTIVO": "SI",
    }
    row.update(overrides)
    return [row[column] for column in HEADERS]


def _write_xlsx(directory, rows, *, sheet_name="PRODUCTOS_AIDA", headers=None):
    path = Path(directory) / "productos.xlsx"
    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = sheet_name
    worksheet.append(headers if headers is not None else HEADERS)
    for row in rows:
        worksheet.append(row)
    extra = workbook.create_sheet("ERRORES_POR_REVISAR")
    extra.append(["no se debe leer"])
    workbook.save(path)
    return path


class ImportProductsCommandTests(TestCase):
    def _run(self, *args):
        output = StringIO()
        call_command("import_products", *args, stdout=output)
        return output.getvalue()

    def test_missing_file_raises(self):
        with self.assertRaisesMessage(CommandError, "El archivo no existe"):
            self._run("archivo-inexistente.xlsx")

    def test_missing_sheet_raises(self):
        with TemporaryDirectory() as directory:
            path = _write_xlsx(directory, [_valid_row()], sheet_name="OTRA")
            with self.assertRaisesMessage(CommandError, "No existe la hoja"):
                self._run(str(path))

        self.assertEqual(Product.objects.count(), 0)

    def test_missing_required_column_raises(self):
        headers = [column for column in HEADERS if column != "UNIDAD"]
        with TemporaryDirectory() as directory:
            path = _write_xlsx(
                directory,
                [["2-1-239", "TECLADO", "K636H", "Intrusión", "EQUIPO", "SI"]],
                headers=headers,
            )
            with self.assertRaisesMessage(CommandError, "Faltan columnas requeridas"):
                self._run(str(path))

        self.assertEqual(Product.objects.count(), 0)

    def test_valid_product_is_imported(self):
        with TemporaryDirectory() as directory:
            path = _write_xlsx(directory, [_valid_row()])
            output = self._run(str(path))

        product = Product.objects.get(product_code="2-1-239")
        self.assertEqual(product.name, "TECLADO LED PARADOX")
        self.assertEqual(product.reference, "K636H")
        self.assertEqual(product.category, ProductCategory.INTRUSION)
        self.assertEqual(product.product_type, Product.ProductType.EQUIPMENT)
        self.assertEqual(product.unit, Product.Unit.UNIT)
        self.assertTrue(product.active)
        self.assertIn("Productos creados: 1", output)
        self.assertIn("Importación completada correctamente.", output)

    def test_dry_run_does_not_create_products(self):
        with TemporaryDirectory() as directory:
            path = _write_xlsx(directory, [_valid_row()])
            output = self._run(str(path), "--dry-run")

        self.assertEqual(Product.objects.count(), 0)
        self.assertIn("DRY-RUN: no se realizaron cambios.", output)
        self.assertIn("Nuevas: 1", output)

    def test_existing_code_is_omitted(self):
        Product.objects.create(
            product_code="2-1-239",
            name="Nombre anterior",
            reference="OLD",
            category=ProductCategory.INTRUSION,
            product_type=Product.ProductType.EQUIPMENT,
            unit=Product.Unit.UNIT,
        )
        with TemporaryDirectory() as directory:
            path = _write_xlsx(directory, [_valid_row()])
            output = self._run(str(path))

        product = Product.objects.get(product_code="2-1-239")
        self.assertEqual(Product.objects.count(), 1)
        self.assertEqual(product.name, "Nombre anterior")
        self.assertEqual(product.reference, "OLD")
        self.assertIn("Productos creados: 0", output)
        self.assertIn("Productos existentes omitidos: 1", output)

    def test_update_existing_updates_allowed_fields(self):
        product = Product.objects.create(
            product_code="2-1-239",
            name="Nombre anterior",
            reference="OLD",
            category=ProductCategory.INTRUSION,
            product_type=Product.ProductType.EQUIPMENT,
            unit=Product.Unit.UNIT,
            active=False,
        )
        with TemporaryDirectory() as directory:
            path = _write_xlsx(directory, [_valid_row()])
            output = self._run(str(path), "--update-existing")

        product.refresh_from_db()
        self.assertEqual(product.name, "TECLADO LED PARADOX")
        self.assertEqual(product.reference, "K636H")
        self.assertEqual(product.category, ProductCategory.INTRUSION)
        self.assertEqual(product.product_type, Product.ProductType.EQUIPMENT)
        self.assertEqual(product.unit, Product.Unit.UNIT)
        self.assertTrue(product.active)
        self.assertIn("Productos actualizados: 1", output)

    def test_update_existing_does_not_change_product_code(self):
        product = Product.objects.create(
            product_code="2-1-239",
            name="Nombre anterior",
            category=ProductCategory.INTRUSION,
            product_type=Product.ProductType.EQUIPMENT,
            unit=Product.Unit.UNIT,
        )
        original_pk = product.pk
        with TemporaryDirectory() as directory:
            path = _write_xlsx(directory, [_valid_row(PRODUCTO="Nuevo nombre")])
            self._run(str(path), "--update-existing")

        product.refresh_from_db()
        self.assertEqual(product.pk, original_pk)
        self.assertEqual(product.product_code, "2-1-239")
        self.assertEqual(product.name, "Nuevo nombre")

    def test_invalid_code_fails(self):
        with TemporaryDirectory() as directory:
            path = _write_xlsx(
                directory,
                [_valid_row(CODIGO_PRODUCTO="2-1")],
            )
            with self.assertRaises(CommandError):
                self._run(str(path))

        self.assertEqual(Product.objects.count(), 0)

    def test_incompatible_category_fails(self):
        with TemporaryDirectory() as directory:
            path = _write_xlsx(
                directory,
                [_valid_row(CATEGORIA="CCTV")],
            )
            with self.assertRaises(CommandError):
                self._run(str(path))

        self.assertEqual(Product.objects.count(), 0)

    def test_materials_prefix_with_equipment_fails(self):
        with TemporaryDirectory() as directory:
            path = _write_xlsx(
                directory,
                [
                    _valid_row(
                        CODIGO_PRODUCTO="1-5-12",
                        PRODUCTO="Cable",
                        CATEGORIA="Materiales y accesorios",
                        TIPO_PRODUCTO="EQUIPO",
                    )
                ],
            )
            with self.assertRaises(CommandError):
                self._run(str(path))

        self.assertEqual(Product.objects.count(), 0)

    def test_invalid_unit_fails(self):
        with TemporaryDirectory() as directory:
            path = _write_xlsx(
                directory,
                [_valid_row(UNIDAD="LITRO")],
            )
            with self.assertRaises(CommandError):
                self._run(str(path))

        self.assertEqual(Product.objects.count(), 0)

    def test_active_si_maps_to_true(self):
        with TemporaryDirectory() as directory:
            path = _write_xlsx(directory, [_valid_row(ACTIVO="SÍ")])
            self._run(str(path))

        self.assertTrue(Product.objects.get(product_code="2-1-239").active)

    def test_active_no_maps_to_false(self):
        with TemporaryDirectory() as directory:
            path = _write_xlsx(directory, [_valid_row(ACTIVO="NO")])
            self._run(str(path))

        self.assertFalse(Product.objects.get(product_code="2-1-239").active)

    def test_duplicate_codes_in_excel_block_import(self):
        with TemporaryDirectory() as directory:
            path = _write_xlsx(
                directory,
                [
                    _valid_row(),
                    _valid_row(PRODUCTO="Otra fila"),
                    _valid_row(
                        CODIGO_PRODUCTO="1-1-10",
                        PRODUCTO="Cámara",
                        CATEGORIA="CCTV",
                    ),
                ],
            )
            output = StringIO()
            with self.assertRaises(CommandError):
                call_command("import_products", str(path), stdout=output)

        self.assertEqual(Product.objects.count(), 0)
        report = output.getvalue()
        self.assertIn("duplicado", report.casefold())
        self.assertIn("2-1-239", report)

    def test_invalid_row_prevents_saving_valid_rows(self):
        with TemporaryDirectory() as directory:
            path = _write_xlsx(
                directory,
                [
                    _valid_row(),
                    _valid_row(
                        CODIGO_PRODUCTO="1-1-10",
                        PRODUCTO="Cámara",
                        CATEGORIA="CCTV",
                        UNIDAD="LITRO",
                    ),
                ],
            )
            with self.assertRaises(CommandError):
                self._run(str(path))

        self.assertEqual(Product.objects.count(), 0)

    def test_importing_same_file_twice_is_idempotent(self):
        with TemporaryDirectory() as directory:
            path = _write_xlsx(directory, [_valid_row()])
            first = self._run(str(path))
            second = self._run(str(path))

        self.assertEqual(Product.objects.count(), 1)
        self.assertIn("Productos creados: 1", first)
        self.assertIn("Productos creados: 0", second)
        self.assertIn("Productos existentes omitidos: 1", second)
