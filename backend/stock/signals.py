"""Any save or delete that can move a stock figure bumps that business's stock version, so the cached
batch in stock/on_hand_batch.py is recomputed on the next read. Writes made through the API are also
covered by StockVersionMiddleware (config/request_logging.py), which runs after the request commits
and so catches bulk_create/update() calls these signals never see."""

from django.db.models.signals import post_delete, post_save

from .on_hand_batch import bump_stock_version


def _bump_for_business(sender, instance, **kwargs):
    business_id = getattr(instance, "business_id", None)
    if business_id:
        bump_stock_version(business_id)


def _bump_via(parent_model, fk_attname):
    """For a line row without a business of its own: find it through its parent."""

    def handler(sender, instance, **kwargs):
        parent_id = getattr(instance, fk_attname, None)
        if parent_id is None:
            return
        business_id = (
            parent_model.objects.filter(pk=parent_id).values_list("business_id", flat=True).first()
        )
        if business_id:
            bump_stock_version(business_id)

    return handler


def connect() -> None:
    from counts.models import CountLine, StockCount
    from purchases.models import Purchase, PurchaseLine
    from sales.models import Sale
    from wastage.models import WastageEntry

    from .models import (
        Base,
        BaseIngredient,
        SellItem,
        SellItemBase,
        SellItemIngredient,
        StockItem,
    )

    for model in (Sale, Purchase, WastageEntry, StockCount, StockItem, SellItem, Base):
        for signal in (post_save, post_delete):
            signal.connect(
                _bump_for_business,
                sender=model,
                weak=False,
                dispatch_uid=f"stockver-{model.__name__}",
            )
    for model, parent, attname in (
        (CountLine, StockCount, "count_id"),
        (PurchaseLine, Purchase, "purchase_id"),
        (SellItemIngredient, SellItem, "sell_item_id"),
        (SellItemBase, SellItem, "sell_item_id"),
        (BaseIngredient, Base, "base_id"),
    ):
        handler = _bump_via(parent, attname)
        for signal in (post_save, post_delete):
            signal.connect(
                handler, sender=model, weak=False, dispatch_uid=f"stockver-{model.__name__}"
            )
