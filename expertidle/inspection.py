"""Bounded variable inspection without calling user-defined repr/properties/iterators."""
from __future__ import annotations
import itertools

PRIMITIVES = (type(None), bool, int, float, complex, str, bytes)
CONTAINERS = (list, tuple, dict, set, frozenset)


def exact_type(kind, allowed):
    # Tuple membership uses equality; a user-defined metaclass can override it.
    return any(kind is item for item in allowed)


def preview(value, limit=160):
    kind = type(value)
    try:
        if kind is int and value.bit_length() > 1500: return f'<int: {value.bit_length()} bits>'
        if kind is str: return repr(value[:limit]) + ('…' if len(value) > limit else '')
        if kind is bytes: return repr(value[:limit]) + ('…' if len(value) > limit else '')
        if exact_type(kind, PRIMITIVES): return repr(value)[:limit]
        if exact_type(kind, CONTAINERS):
            count=len(value);ending='элементов' if 11<=count%100<=14 else 'элемент' if count%10==1 else 'элемента' if 2<=count%10<=4 else 'элементов'
            return f'{kind.__name__} · {count} {ending}'
        # type.__getattribute__ bypasses a custom metaclass attribute getter.
        name = type.__dict__['__name__'].__get__(kind, type)
        return f'<{name} object>'
    except BaseException:
        return '<не удалось прочитать>'


class Inspector:
    def __init__(self):
        self.objects = {}
        self.generation = 0
        self.serial = 0

    def reset(self):
        self.objects.clear(); self.serial = 0; self.generation += 1

    def item(self, name, value):
        expandable = exact_type(type(value), CONTAINERS)
        handle = None
        if expandable and self.serial < 10000:
            self.serial += 1
            handle = f'{self.generation}:{self.serial}'
            self.objects[handle] = value
        try: typename = type.__dict__['__name__'].__get__(type(value), type)
        except BaseException: typename = '?'
        return {'name': str(name)[:200], 'type': typename, 'value': preview(value), 'handle': handle}

    def namespace(self, namespace, maximum=250):
        self.reset()
        try:
            items = list(itertools.islice(((k,v) for k,v in namespace.items() if type(k) is str and not k.startswith('__')), maximum+1))
        except RuntimeError:
            return [{'name':'…','type':'busy','value':'Словарь изменился в другом потоке. Обновите список.','handle':None}]
        result = [self.item(k,v) for k,v in items[:maximum]]
        if len(items)>maximum: result.append({'name':'…','type':'limit','value':f'Показаны первые {maximum} переменных','handle':None})
        return result

    def children(self, handle, offset=0, limit=100):
        value = self.objects.get(handle)
        kind = type(value)
        if value is None or not exact_type(kind, CONTAINERS): return {'items': [], 'stale': True}
        offset, limit = min(100000,max(0,int(offset))), min(100,max(1,int(limit)))
        if kind is dict:
            pairs = ((preview(k,60),v) for k,v in itertools.islice(dict.items(value),offset,offset+limit))
        elif exact_type(kind, (list, tuple)):
            pairs = ((f'[{n}]',value[n]) for n in range(offset,min(len(value),offset+limit)))
        else:
            pairs = ((f'[{n}]',v) for n,v in enumerate(itertools.islice(iter(value),offset,offset+limit),offset))
        return {'items':[self.item(k,v) for k,v in pairs], 'next': offset+limit if len(value)>offset+limit else None, 'stale': False}
