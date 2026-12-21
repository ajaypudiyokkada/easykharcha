"""One-off cleanup for the Brew & Bites demo business (id 25) only: merges stock items that are the
same ingredient under different names ("Onion", "Onion, sliced", "Onions"; "Maida", "Refined flour").

Dry run by default — it prints what it would merge and changes nothing. Pass --apply to do it.
For each group it keeps one item, moves every recipe line, batch line, purchase, count, wastage
entry and alias to it, then turns the duplicate off. A group is skipped (and listed) when its items
use different units, or when moving a row would break a uniqueness rule other than a recipe or batch
line (those are summed).

    python manage.py merge_duplicate_stock            # dry run
    python manage.py merge_duplicate_stock --apply
"""

from collections import defaultdict

from django.core.management.base import BaseCommand, CommandError
from django.db import IntegrityError, transaction

from ai.ingredient_names import display_name, is_clean_name, match_key, split_note
from businesses.models import Business
from stock.models import BaseIngredient, SellItemIngredient, StockItem

# The only business this command will touch.
DEMO_BUSINESS_ID = 25


def _usage(item: StockItem) -> int:
    total = 0
    for rel in StockItem._meta.related_objects:
        if rel.one_to_many:
            total += getattr(item, rel.get_accessor_name()).count()
    return total


def merge_groups(business: Business) -> list[list[StockItem]]:
    groups: dict[str, list[StockItem]] = defaultdict(list)
    for item in business.stock_items.order_by("id"):
        groups[match_key(item.name)].append(item)
    return [items for items in groups.values() if len(items) > 1]


def is_clean(name: str) -> bool:
    """No prep words, brackets or "for ..." text in the name."""
    return is_clean_name(name)


def pick_keeper(items: list[StockItem]) -> StockItem:
    """A stock item is what the restaurant buys, so its name is the plain ingredient: the item
    already called the plain name wins even with less use; then any item with no prep words; then
    the most used (which gets renamed). Ties: active, then the oldest."""
    return sorted(
        items,
        key=lambda i: (
            i.name != display_name(i.name),
            not is_clean(i.name),
            -_usage(i),
            not i.active,
            i.id,
        ),
    )[0]


def final_name(keeper: StockItem) -> str:
    """The name the kept item ends up with: unchanged when it has no prep words."""
    return keeper.name if is_clean(keeper.name) else display_name(keeper.name)


def _move_rows(duplicate: StockItem, keeper: StockItem) -> dict[str, int]:
    moved: dict[str, int] = {}
    prep_note = split_note(duplicate.name)[1]
    for rel in StockItem._meta.related_objects:
        if not rel.one_to_many:
            continue
        model = rel.related_model
        field = rel.field.name
        rows = list(model.objects.filter(**{field: duplicate}))
        for row in rows:
            try:
                with transaction.atomic():
                    setattr(row, field, keeper)
                    fields = [field]
                    if model is SellItemIngredient and prep_note and not row.note:
                        row.note = prep_note
                        fields.append("note")
                    row.save(update_fields=fields)
                moved[model.__name__] = moved.get(model.__name__, 0) + 1
            except IntegrityError:
                if model is SellItemIngredient:
                    twin = SellItemIngredient.objects.get(
                        sell_item=row.sell_item, stock_item=keeper
                    )
                    twin.quantity += row.quantity
                    if (row.note or prep_note) and not twin.note:
                        twin.note = row.note or prep_note
                    twin.save(update_fields=["quantity", "note"])
                    row.delete()
                elif model is BaseIngredient:
                    twin = BaseIngredient.objects.get(base=row.base, stock_item=keeper)
                    twin.quantity += row.quantity
                    twin.save(update_fields=["quantity"])
                    row.delete()
                else:
                    raise
                moved[model.__name__] = moved.get(model.__name__, 0) + 1
    return moved


class Command(BaseCommand):
    help = "Merge duplicate stock items for the Brew & Bites demo business (id 25). Dry run by default."

    def add_arguments(self, parser):
        parser.add_argument("--business", type=int, default=DEMO_BUSINESS_ID)
        parser.add_argument("--apply", action="store_true", help="Do it (default is a dry run).")

    def handle(self, *args, **options):
        if options["business"] != DEMO_BUSINESS_ID:
            raise CommandError(
                f"This cleanup is only for the demo business (id {DEMO_BUSINESS_ID})."
            )
        try:
            business = Business.objects.get(id=DEMO_BUSINESS_ID)
        except Business.DoesNotExist as exc:
            raise CommandError(f"Business {DEMO_BUSINESS_ID} does not exist here.") from exc

        apply = options["apply"]
        self.stdout.write(
            f"{'APPLYING' if apply else 'DRY RUN'} — business {business.id} ({business.name})"
        )
        groups = merge_groups(business)
        if not groups:
            self.stdout.write("No duplicate stock items found.")

        merged_total = 0
        for items in groups:
            keeper = pick_keeper(items)
            duplicates = [i for i in items if i.id != keeper.id]
            names = ", ".join(f"#{i.id} {i.name!r}" for i in items)
            if len({i.unit for i in items}) > 1:
                self.stdout.write(f"SKIP  {names} — different units, merge by hand.")
                continue
            self.stdout.write(f"MERGE {names} -> keep #{keeper.id} {final_name(keeper)!r}")
            if not apply:
                merged_total += len(duplicates)
                continue
            try:
                with transaction.atomic():
                    for dup in duplicates:
                        moved = _move_rows(dup, keeper)
                        dup.active = False
                        dup.save(update_fields=["active"])
                        self.stdout.write(f"      moved from #{dup.id}: {moved or 'nothing'}")
                    if not keeper.active:
                        keeper.active = True
                    if not is_clean(keeper.name):
                        plain = display_name(keeper.name)
                        prep_note = split_note(keeper.name)[1]
                        for other in business.stock_items.exclude(id=keeper.id).filter(
                            name__iexact=plain
                        ):
                            other.name = f"{other.name} (merged {other.id})"
                            other.save(update_fields=["name"])
                        if prep_note:
                            keeper.used_in.filter(note="").update(note=prep_note)
                        keeper.name = plain
                    keeper.save(update_fields=["active", "name"])
                merged_total += len(duplicates)
            except IntegrityError as exc:
                self.stdout.write(f"SKIP  group above — a uniqueness rule blocked it ({exc}).")

        in_group = {i.id for items in groups for i in items}
        renamed_total = 0
        for item in business.stock_items.order_by("id"):
            if item.id in in_group or is_clean(item.name):
                continue
            plain = display_name(item.name)
            if business.stock_items.exclude(id=item.id).filter(name__iexact=plain).exists():
                continue
            self.stdout.write(f"RENAME #{item.id} {item.name!r} -> {plain!r}")
            if apply:
                prep_note = split_note(item.name)[1]
                if prep_note:
                    item.used_in.filter(note="").update(note=prep_note)
                item.name = plain
                item.save(update_fields=["name"])
            renamed_total += 1

        verb = "merged" if apply else "would merge"
        self.stdout.write(
            f"Done: {verb} {merged_total} duplicate item(s), {renamed_total} rename(s)."
        )
        if not apply:
            self.stdout.write("Nothing was changed. Run again with --apply to do it.")
