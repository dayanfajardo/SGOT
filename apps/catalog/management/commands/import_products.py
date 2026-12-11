import unicodedata
from collections import Counter
from pathlib import Path

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from openpyxl import load_workbook

from apps.catalog.models import Product, ProductCategory

SHEET_NAME = "PRODUCTOS_AIDA"
REQUIRED_COLUMNS = (
    "CODIGO_PRODUCTO",
    "PRODUCTO",
    "REFERENCIA",
    "CATEGORIA",
    "TIPO_PRODUCTO",
    "UNIDAD",
    "ACTIVO",
)
UPDATE_FIELDS = (
    "name",
    "reference",
    "category",
    "product_type",
    "unit",
    "active",
)
TRUE_ACTIVE_VALUES = frozenset({"si", "true", "1", "activo"})
FALSE_ACTIVE_VALUES = frozenset({"no", "false", "0", "inactivo"})


def _fold(text):
    decomposed = unicodedata.normalize("NFKD", str(text).strip())
    without_marks = "".join(
        character for character in decomposed if not unicodedata.combining(character)
    )
    return without_marks.casefold()


def _cell_to_text(value):
    if value is None:
        return ""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if value.is_integer():
            return str(int(value))
        return str(value)
    return str(value)


def _normalize_code(value):
    return _cell_to_text(value).strip()


def _normalize_name(value):
    text = _cell_to_text(value).strip().replace("\r\n", "\n").replace("\r", "\n")
    text = text.replace("\n", " ")
    return " ".join(text.split())


def _normalize_reference(value):
    return _cell_to_text(value).strip()


def _choice_lookup(choices):
    lookup = {}
    for value, label in choices:
        lookup[_fold(value)] = value
        lookup[_fold(label)] = value
    return lookup


def _map_choice(raw_value, lookup, field_label):
    text = _cell_to_text(raw_value).strip()
    if not text:
        raise ValueError(f"{field_label} está vacío.")
    mapped = lookup.get(_fold(text))
    if mapped is None:
        raise ValueError(f"{field_label} no válido: {text}")
    return mapped


def _parse_active(raw_value):
    if raw_value is None or _cell_to_text(raw_value).strip() == "":
        return True
    if isinstance(raw_value, bool):
        return raw_value
    if isinstance(raw_value, (int, float)) and not isinstance(raw_value, bool):
        if raw_value == 1:
            return True
        if raw_value == 0:
            return False
    folded = _fold(_cell_to_text(raw_value))
    if folded in TRUE_ACTIVE_VALUES:
        return True
    if folded in FALSE_ACTIVE_VALUES:
        return False
    raise ValueError(f"ACTIVO no válido: {_cell_to_text(raw_value).strip()}")


def _row_value(values, index_by_name, column_name):
    index = index_by_name[column_name]
    if index >= len(values):
        return None
    return values[index]


def _format_validation_error(exc):
    if hasattr(exc, "message_dict"):
        parts = []
        for field, messages in exc.message_dict.items():
            for message in messages:
                parts.append(f"{field}: {message}")
        return " ".join(parts)
    return " ".join(exc.messages)


class Command(BaseCommand):
    help = (
        "Importa productos desde un archivo Excel preparado para AIDA "
        "(hoja PRODUCTOS_AIDA)."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "archivo",
            help="Ruta al archivo .xlsx con la hoja PRODUCTOS_AIDA.",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Valida el archivo sin guardar cambios.",
        )
        parser.add_argument(
            "--update-existing",
            action="store_true",
            help=(
                "Actualiza nombre, referencia, categoría, tipo, unidad y "
                "activo de productos cuyo código ya existe."
            ),
        )

    def handle(self, *args, **options):
        path = Path(options["archivo"]).expanduser()
        dry_run = options["dry_run"]
        update_existing = options["update_existing"]

        if not path.is_file():
            raise CommandError(f"El archivo no existe: {path}")

        category_lookup = _choice_lookup(ProductCategory.choices)
        type_lookup = _choice_lookup(Product.ProductType.choices)
        unit_lookup = _choice_lookup(Product.Unit.choices)

        raw_rows = self._read_rows(path)
        errors = []
        creates = []
        updates = []
        omitted = 0
        unchanged = 0

        duplicate_codes = {
            code
            for code, count in Counter(
                row["product_code"] for row in raw_rows if row["product_code"]
            ).items()
            if count > 1
        }

        existing_by_code = {
            product.product_code: product
            for product in Product.objects.filter(
                product_code__in=[
                    row["product_code"] for row in raw_rows if row["product_code"]
                ]
            )
        }

        for row in raw_rows:
            excel_row = row["excel_row"]
            product_code = row["product_code"]
            name = row["name"]

            if product_code and product_code in duplicate_codes:
                errors.append(
                    (
                        excel_row,
                        product_code,
                        name,
                        "Código duplicado dentro del archivo. "
                        "Ninguna ocurrencia se importará.",
                    )
                )
                continue

            try:
                mapped = self._map_row(
                    row,
                    category_lookup=category_lookup,
                    type_lookup=type_lookup,
                    unit_lookup=unit_lookup,
                )
            except ValueError as exc:
                errors.append((excel_row, product_code, name, str(exc)))
                continue

            existing = existing_by_code.get(mapped["product_code"])
            if existing is None:
                product = Product(**mapped)
                try:
                    product.full_clean()
                except ValidationError as exc:
                    errors.append(
                        (
                            excel_row,
                            mapped["product_code"],
                            mapped["name"],
                            _format_validation_error(exc),
                        )
                    )
                    continue
                creates.append(product)
                continue

            if not update_existing:
                omitted += 1
                continue

            original = {field: getattr(existing, field) for field in UPDATE_FIELDS}
            for field in UPDATE_FIELDS:
                setattr(existing, field, mapped[field])
            try:
                existing.full_clean()
            except ValidationError as exc:
                errors.append(
                    (
                        excel_row,
                        mapped["product_code"],
                        mapped["name"],
                        _format_validation_error(exc),
                    )
                )
                for field, value in original.items():
                    setattr(existing, field, value)
                continue

            if any(getattr(existing, field) != original[field] for field in UPDATE_FIELDS):
                updates.append(existing)
            else:
                unchanged += 1

        valid_count = len(creates) + len(updates) + omitted + unchanged
        self._print_header(path)
        self._print_preview(
            read_count=len(raw_rows),
            valid_count=valid_count,
            create_count=len(creates),
            omitted_count=omitted,
            update_count=len(updates),
            unchanged_count=unchanged,
            error_count=len(errors),
        )
        if errors:
            self._print_errors(errors)

        if errors:
            if dry_run:
                self.stdout.write("DRY-RUN: no se realizaron cambios.")
            raise CommandError(
                "La importación no se realizó. Corrija el archivo y vuelva a ejecutar."
            )

        if dry_run:
            self.stdout.write("DRY-RUN: no se realizaron cambios.")
            return

        with transaction.atomic():
            for product in creates:
                product.save()
            for product in updates:
                product.save()

        self.stdout.write("")
        self.stdout.write(f"Productos creados: {len(creates)}")
        self.stdout.write(f"Productos actualizados: {len(updates)}")
        self.stdout.write(f"Productos existentes omitidos: {omitted}")
        if update_existing:
            self.stdout.write(f"Productos existentes sin cambios: {unchanged}")
        self.stdout.write("Errores: 0")
        self.stdout.write("")
        self.stdout.write(self.style.SUCCESS("Importación completada correctamente."))

    def _read_rows(self, path):
        try:
            workbook = load_workbook(path, read_only=True, data_only=True)
        except Exception as exc:
            raise CommandError(f"No se pudo leer el archivo Excel: {exc}") from exc

        try:
            if SHEET_NAME not in workbook.sheetnames:
                raise CommandError(
                    f"No existe la hoja {SHEET_NAME} en el archivo."
                )
            worksheet = workbook[SHEET_NAME]
            rows_iter = worksheet.iter_rows(values_only=True)
            try:
                header_row = next(rows_iter)
            except StopIteration as exc:
                raise CommandError(
                    f"La hoja {SHEET_NAME} no tiene encabezados."
                ) from exc

            headers = [_cell_to_text(value).strip() for value in header_row]
            missing = [column for column in REQUIRED_COLUMNS if column not in headers]
            if missing:
                raise CommandError(
                    "Faltan columnas requeridas: " + ", ".join(missing)
                )
            index_by_name = {
                name: position for position, name in enumerate(headers) if name
            }

            raw_rows = []
            for excel_row, values in enumerate(rows_iter, start=2):
                values = list(values or ())
                product_code = _normalize_code(
                    _row_value(values, index_by_name, "CODIGO_PRODUCTO")
                )
                name = _normalize_name(
                    _row_value(values, index_by_name, "PRODUCTO")
                )
                reference = _normalize_reference(
                    _row_value(values, index_by_name, "REFERENCIA")
                )
                category = _row_value(values, index_by_name, "CATEGORIA")
                product_type = _row_value(values, index_by_name, "TIPO_PRODUCTO")
                unit = _row_value(values, index_by_name, "UNIDAD")
                active = _row_value(values, index_by_name, "ACTIVO")

                if not any(
                    [
                        product_code,
                        name,
                        reference,
                        _cell_to_text(category).strip(),
                        _cell_to_text(product_type).strip(),
                        _cell_to_text(unit).strip(),
                        _cell_to_text(active).strip(),
                    ]
                ):
                    continue

                raw_rows.append(
                    {
                        "excel_row": excel_row,
                        "product_code": product_code,
                        "name": name,
                        "reference": reference,
                        "category": category,
                        "product_type": product_type,
                        "unit": unit,
                        "active": active,
                    }
                )
            return raw_rows
        finally:
            workbook.close()

    def _map_row(self, row, *, category_lookup, type_lookup, unit_lookup):
        product_code = row["product_code"]
        if not product_code:
            raise ValueError("CODIGO_PRODUCTO está vacío.")
        name = row["name"]
        if not name:
            raise ValueError("PRODUCTO está vacío.")
        return {
            "product_code": product_code,
            "name": name,
            "reference": row["reference"],
            "category": _map_choice(
                row["category"],
                category_lookup,
                "CATEGORIA",
            ),
            "product_type": _map_choice(
                row["product_type"],
                type_lookup,
                "TIPO_PRODUCTO",
            ),
            "unit": _map_choice(row["unit"], unit_lookup, "UNIDAD"),
            "active": _parse_active(row["active"]),
        }

    def _print_header(self, path):
        self.stdout.write(f"ARCHIVO: {path}")
        self.stdout.write(f"HOJA: {SHEET_NAME}")
        self.stdout.write("")

    def _print_preview(
        self,
        *,
        read_count,
        valid_count,
        create_count,
        omitted_count,
        update_count,
        unchanged_count,
        error_count,
    ):
        self.stdout.write(f"Filas leídas: {read_count}")
        self.stdout.write(f"Válidas: {valid_count}")
        self.stdout.write(f"Nuevas: {create_count}")
        self.stdout.write(f"Existentes omitidas: {omitted_count}")
        self.stdout.write(f"Existentes sin cambios: {unchanged_count}")
        self.stdout.write(f"A actualizar: {update_count}")
        self.stdout.write(f"Errores: {error_count}")
        self.stdout.write("")

    def _print_errors(self, errors):
        self.stdout.write("Fila Excel | Código | Producto | Error")
        for excel_row, product_code, name, message in errors:
            self.stdout.write(
                f"{excel_row} | {product_code} | {name} | {message}"
            )
        self.stdout.write("")
