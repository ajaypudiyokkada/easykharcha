"""Small read helper shared by the invoice and sales-by-invoice serializers: the order (if any) behind
an invoice and its tokens. Duck-typed on purpose, so invoices/ and sales/ never import orders.models."""


def order_info(invoice) -> dict:
    """{"order_id", "order_label", "tokens": [{id, display, status}]}; all empty for an invoice made
    without an order (every invoice before the add-on, and every manual or imported one)."""
    try:
        order = invoice.order
    except Exception:  # RelatedObjectDoesNotExist: no order for this invoice
        order = None
    if order is None:
        return {"order_id": None, "order_label": None, "tokens": []}
    return {
        "order_id": order.id,
        "order_label": order.label,
        "tokens": [
            {
                "id": token.id,
                "display": token.display,
                "status": token.status,
                "delivered": token.delivered_at is not None,
                "delivered_at": token.delivered_at.isoformat() if token.delivered_at else None,
            }
            for token in order.tokens.all()
        ],
    }
