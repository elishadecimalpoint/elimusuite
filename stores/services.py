from decimal import Decimal

from django.db import transaction

from .models import StoreItem, StockMovement, Q2


class StockError(ValueError):
    pass


@transaction.atomic
def record(item, kind, quantity, unit_cost=None, user=None, **extra):
    """Post one movement and update the item's balance and weighted average cost."""
    item = StoreItem.objects.select_for_update().get(pk=item.pk)
    qty = Decimal(str(quantity)).quantize(Q2)
    if kind != 'ADJUST' and qty <= 0:
        raise StockError('Quantity must be more than zero.')
    if kind == 'ADJUST' and qty == 0:
        raise StockError('An adjustment cannot be zero.')
    cost = Decimal(str(unit_cost)).quantize(Q2) if unit_cost not in (None, '') else item.avg_cost
    change = -qty if kind == 'ISSUE' else qty
    new_qty = item.quantity + change
    if new_qty < 0:
        raise StockError(f'Only {item.quantity:g} {item.unit} of {item.name} in store.')
    if kind == 'RECEIPT' and new_qty > 0:
        item.avg_cost = ((item.quantity * item.avg_cost + qty * cost) / new_qty).quantize(Q2)
    elif kind in ('ISSUE', 'RETURN') or (kind == 'ADJUST' and qty < 0):
        cost = item.avg_cost
    item.quantity = new_qty
    item.save(update_fields=['quantity', 'avg_cost', 'updated_at'])
    return StockMovement.objects.create(item=item, kind=kind, quantity=qty, unit_cost=cost, balance_after=new_qty, recorded_by=user, **extra)
