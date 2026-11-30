"""Step 89: the business types offered at signup (BusinessTypeOption, edited in the Django admin)."""


def active_type_keys() -> set[str]:
    from .models import BusinessTypeOption

    return set(BusinessTypeOption.objects.filter(active=True).values_list("key", flat=True))
