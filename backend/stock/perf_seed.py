"""A seeded business for the performance tests and scripts/perf_endpoints.py: counted, bought-only and
untouched stock items, confirmed and unconfirmed dishes, a base, and bill + manual sales over many days.
It imports nothing from the batch module, so it also runs against code from before the batch existed."""

from datetime import timedelta
from decimal import Decimal

from django.utils import timezone

from accounts.models import User
from businesses.creation import create_business
from counts.models import CountLine, CountLineState, CountType, StockCount
from purchases.models import Purchase, PurchaseLine
from sales.models import Sale, SaleSource
from stock.models import (
    Base,
    BaseIngredient,
    RecipeStatus,
    SellItem,
    SellItemBase,
    SellItemIngredient,
    StockItem,
)
from wastage.models import WastageEntry


def seed(test, *, items=12, days=30, dishes=None, mobile="9100008000"):
    """A business with counted, bought-only and untouched items, confirmed and unconfirmed dishes, a
    base, and bill + manual sales over `days` days."""
    owner = User.objects.create_user(mobile=mobile, name="O", password="x-Pass-1")
    business = create_business(user=owner, name="Shop", business_type="cafe")
    now = timezone.now()
    stock = [
        StockItem.objects.create(
            business=business,
            name=f"Item {n}",
            unit="piece",
            unit_family="count",
            created_by=owner,
        )
        for n in range(items)
    ]
    dishes = []
    for n in range(dishes or max(3, items // 2)):
        dish = SellItem.objects.create(
            business=business,
            name=f"Dish {n}",
            selling_price=Decimal("100"),
            created_by=owner,
            recipe_status=RecipeStatus.UNCONFIRMED if n % 4 == 3 else RecipeStatus.CONFIRMED,
        )
        for offset in (0, 1):
            SellItemIngredient.objects.create(
                sell_item=dish,
                stock_item=stock[(n + offset * 3) % items],
                quantity=Decimal(n + offset + 1) / 2,
            )
        dishes.append(dish)
    # An inactive dish and one with no recipe never count.
    SellItem.objects.create(
        business=business,
        name="Retired",
        selling_price=Decimal("1"),
        active=False,
        created_by=owner,
        recipe_status=RecipeStatus.CONFIRMED,
    )
    # A base used by two dishes: reaches one stock item only through its batch formula.
    base = Base.objects.create(
        business=business,
        name="Gravy",
        unit_family="weight",
        batch_yield_qty=Decimal("2000"),
        created_by=owner,
    )
    BaseIngredient.objects.create(
        base=base, stock_item=stock[items - 1], quantity_per_1000=Decimal("300")
    )
    for dish in dishes[:2]:
        SellItemBase.objects.create(sell_item=dish, base=base, quantity=Decimal("150"))

    # Counts: most items counted a few days ago, some twice, the last two never counted.
    first = StockCount.objects.create(
        business=business,
        count_type=CountType.OPENING,
        business_date=timezone.localdate() - timedelta(days=days),
        counted_by=owner,
        deadline_at=now,
    )
    second = StockCount.objects.create(
        business=business,
        count_type=CountType.CLOSING,
        business_date=timezone.localdate() - timedelta(days=5),
        counted_by=owner,
        deadline_at=now,
    )
    StockCount.objects.filter(id=first.id).update(submitted_at=now - timedelta(days=days))
    StockCount.objects.filter(id=second.id).update(submitted_at=now - timedelta(days=5))
    for n, item in enumerate(stock[: items - 2]):
        CountLine.objects.create(
            count=first, stock_item=item, counted_qty=Decimal(50 + n), state=CountLineState.COUNTED
        )
        if n % 2 == 0:
            CountLine.objects.create(
                count=second,
                stock_item=item,
                counted_qty=Decimal(20 + n),
                state=CountLineState.COUNTED,
            )
        elif n % 5 == 0:
            CountLine.objects.create(count=second, stock_item=item, state=CountLineState.SKIPPED)

    # Purchases and wastage, before and after the counts; never-counted items bought too.
    for n, item in enumerate(stock):
        for age in (days - 2, 7, 3, 1):
            purchase = Purchase.objects.create(
                business=business,
                purchase_date_time=now - timedelta(days=age),
                total_amount=Decimal("0"),
                recorded_by=owner,
            )
            if n < items - 1 or age < 4:
                PurchaseLine.objects.create(
                    purchase=purchase,
                    stock_item=item,
                    quantity=Decimal(age + 1),
                    unit_price=Decimal("5"),
                    line_total=Decimal(5 * (age + 1)),
                )
        if n % 3 == 0:
            WastageEntry.objects.create(
                business=business,
                stock_item=item,
                quantity=Decimal("1.5"),
                recorded_by=owner,
                reason="spoiled",
            )
    WastageEntry.objects.update(recorded_at=now - timedelta(days=2))
    Purchase.objects.filter(business=business).filter(
        purchase_date_time__lt=now - timedelta(days=days - 1)
    ).update(is_deleted=False)

    # Sales: a bill sale every day, manual totals, one before a count and one deleted.
    for day in range(days):
        stamp = now - timedelta(days=day, hours=1)
        for n, dish in enumerate(dishes):
            sale = Sale.objects.create(
                business=business,
                sell_item=dish,
                business_date=timezone.localdate(stamp),
                quantity=Decimal(1 + (day + n) % 3),
                amount=Decimal("100"),
                source=SaleSource.INVOICE if (day + n) % 2 else SaleSource.MANUAL,
                recorded_by=owner,
            )
            Sale.objects.filter(id=sale.id).update(created_at=stamp)
    Sale.objects.create(
        business=business,
        sell_item=dishes[0],
        business_date=timezone.localdate(),
        quantity=Decimal("9"),
        amount=Decimal("1"),
        is_deleted=True,
        recorded_by=owner,
    )
    test.owner, test.business, test.stock, test.dishes = owner, business, stock, dishes
    return business
