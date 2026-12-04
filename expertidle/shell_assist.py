"""Conservative live namespace completion. No eval(), property or __dir__ calls."""
from __future__ import annotations
import builtins
import inspect
import keyword
import re
import types


def attributes(value):
    result = {}
    if type(value) is types.ModuleType:
        result.update(types.ModuleType.__getattribute__(value, '__dict__'))
        return result
    try:
        dictionary = inspect.getattr_static(value, '__dict__', {})
        if type(dictionary) is types.GetSetDescriptorType:
            dictionary=dictionary.__get__(value,type(value))
        if type(dictionary) is dict:
            result.update(dictionary)
        cls = value if any(base is type for base in type.__getattribute__(type(value),'__mro__')) else type(value)
        for base in type.__getattribute__(cls, '__mro__'):
            result.update({k:v for k,v in type.__getattribute__(base, '__dict__').items()
                           if k not in result})
    except (TypeError, AttributeError):
        pass
    return result


def resolve(expression, namespace):
    names = expression.split('.')
    if not names or not all(name.isidentifier() for name in names):
        raise ValueError('Only dotted names are inspected')
    if names[0] in namespace:
        value = namespace[names[0]]
    else:
        value = vars(builtins)[names[0]]
    for name in names[1:]:
        value = attributes(value)[name]
        if isinstance(value, property):
            raise ValueError('Properties are not executed by completion')
    return value


def complete(source, cursor, namespace):
    prefix = source[:max(0, min(len(source), int(cursor)))]
    match = re.search(r'([\w\.]+)$', prefix, re.UNICODE)
    word = match.group(1) if match else ''
    if '.' in word:
        expression, fragment = word.rsplit('.', 1)
        try:
            choices = attributes(resolve(expression, namespace))
        except (KeyError, ValueError, AttributeError, TypeError):
            return []
    else:
        fragment = word
        choices = {**vars(builtins), **namespace, **dict.fromkeys(keyword.kwlist)}
    result = []
    for name in sorted(choices):
        if not isinstance(name, str) or not name.startswith(fragment):
            continue
        if name.startswith('_') and not fragment.startswith('_'):
            continue
        result.append({'name':name, 'suffix':name[len(fragment):],
                       'type':'function' if callable(choices[name]) else 'name'})
        if len(result) >= 150:
            break
    return result


def calltip(source, cursor, namespace):
    prefix = source[:int(cursor)]
    match = re.search(r'([\w\.]+)\([^()]*$', prefix, re.UNICODE)
    if not match:
        return ''
    name = match.group(1)
    try:
        value = resolve(name, namespace)
    except (KeyError, ValueError, TypeError, AttributeError):
        return ''
    if type(value) is types.FunctionType:
        code = value.__code__
        args = list(code.co_varnames[:code.co_argcount])
        count = code.co_argcount
        kwonly = list(code.co_varnames[count:count+code.co_kwonlyargcount])
        count += code.co_kwonlyargcount
        if code.co_flags & inspect.CO_VARARGS:
            args.append('*'+code.co_varnames[count]); count += 1
        elif kwonly:
            args.append('*')
        args.extend(kwonly)
        if code.co_flags & inspect.CO_VARKEYWORDS:
            args.append('**'+code.co_varnames[count])
        text = name+'('+', '.join(args)+')'
        doc = value.__doc__
    elif any(type(value) is allowed for allowed in (types.BuiltinFunctionType,
                         types.MethodDescriptorType, types.WrapperDescriptorType)):
        signature = getattr(value, '__text_signature__', None)
        text = name + (signature or '(…)')
        doc = value.__doc__
    else:
        return ''
    if type(doc) is str and doc.strip():
        text += '\n' + doc.strip().split('\n')[0][:240]
    return text[:700]
