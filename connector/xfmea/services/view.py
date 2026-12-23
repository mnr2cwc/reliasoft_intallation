"""Read, search and match project records without exposing the store."""
from copy import deepcopy
import math

from ..exceptions import AmbiguousMatchError, RecordNotFoundError, ValidationError
from .schema import _ALL_PARENTS, _FIELDS, _SCALES, _TABLES, _positive


def _parent_key(kind, row):
    if row["parent_id"] is None:
        return None
    return (_TABLES[kind][2] or "item", row["parent_id"])


def _children_index(records):
    children: dict[tuple[str, int] | None, list[tuple[str, int]]] = {}
    for kind in _TABLES:
        for row in sorted(records[kind].values(), key=lambda r: (r["position"] or 0, r["id"])):
            children.setdefault(_parent_key(kind, row), []).append((kind, row["id"]))
    return children


class ProjectView:
    """Read a project snapshot. Traversal and search return copies tagged with kind."""

    def __init__(self, records):
        self._records = records
        self._keys = {}

    def _read(self):
        return self._records

    def get(self, kind, record_id):
        try:
            return self._read()[kind][_positive(record_id)].copy()
        except KeyError:
            raise RecordNotFoundError(f"No {kind} with ID {record_id}") from None

    def records(self):
        return deepcopy(self._read())

    @staticmethod
    def key_fields(kind):
        """Return all editable fields that can participate in a key."""
        if kind not in _FIELDS:
            raise ValidationError("Unknown record type")
        return tuple(_FIELDS[kind])

    def _key_names(self, kind, key):
        allowed = self.key_fields(kind)
        if key is None:
            key = self._keys.get(kind)
        if isinstance(key, str):
            key = (key,)
        if not isinstance(key, (list, tuple)) or not key:
            raise ValidationError(f"Specify a nonempty key for {kind}")
        for field in key:
            if field not in allowed:
                raise ValidationError(f"Unsupported {kind} key field {field}")
        if len(set(key)) != len(key):
            raise ValidationError("Duplicate key field")
        return tuple(key)

    def configure_keys(self, keys):
        """Replace the session's defaults. Per-call keys override them."""
        self._read()
        if not isinstance(keys, dict) or any(key is None for key in keys.values()):
            raise ValidationError("Supply a mapping of record types to key fields")
        self._keys = {kind: self._key_names(kind, key) for kind, key in keys.items()}

    @staticmethod
    def _key_tuple(names, values):
        if not isinstance(values, dict) or set(values) != set(names):
            raise ValidationError(f"Supply exactly these key fields: {', '.join(names)}")
        for field, value in values.items():
            if field.removeprefix("revised_") in _SCALES:
                valid = type(value) in (int, float) and math.isfinite(value)
            else:
                valid = isinstance(value, str) and bool(value.strip()) and "\0" not in value
            if not valid:
                raise ValidationError(f"Missing or invalid key value for {field}")
        return tuple(values[name] for name in names)

    def _scope(self, kind, parent_id):
        if parent_id is not _ALL_PARENTS:
            if parent_id is None:
                if kind != "item":
                    raise ValidationError("Only items can have a root scope")
            else:
                self.get(_TABLES[kind][2] or "item", parent_id)
        return (row for row in self._read()[kind].values()
                if parent_id is _ALL_PARENTS or row["parent_id"] == parent_id)

    def missing_from_import(self, kind, keys, *, key=None, parent_id=_ALL_PARENTS):
        """Report keyed records absent from a complete import scope. Never write."""
        names = self._key_names(kind, key)
        incoming = set()
        for values in keys:
            value = self._key_tuple(names, values)
            if value in incoming:
                raise AmbiguousMatchError(f"Duplicate incoming {kind} key")
            incoming.add(value)
        seen = set()
        missing = []
        for row in self._scope(kind, parent_id):
            value = tuple(row[name] for name in names)
            if any(v is None or isinstance(v, str) and not v.strip() for v in value):
                continue
            if value in seen:
                raise AmbiguousMatchError(f"Ambiguous existing {kind} key")
            seen.add(value)
            if value not in incoming:
                missing.append(dict(row, kind=kind))
        return missing

    def find_by_key(self, kind, *, key=None, parent_id=_ALL_PARENTS, **values):
        """Exact, case-sensitive lookup. None means no match. Multiple matches raise."""
        names = self._key_names(kind, key)
        self._key_tuple(names, values)
        found = None
        for row in self._scope(kind, parent_id):
            if all(row[field] == value for field, value in values.items()):
                if found is not None:
                    raise AmbiguousMatchError(f"Ambiguous {kind} key matches IDs {found['id']} and {row['id']}")
                found = row
        return found.copy() if found is not None else None

    def _tagged(self, kind, record_id):
        return dict(self.get(kind, record_id), kind=kind)

    def parent(self, kind, record_id):
        key = _parent_key(kind, self.get(kind, record_id))
        return self._tagged(*key) if key else None

    def ancestors(self, kind, record_id):
        """Immediate parent first, ending at the root."""
        result = []
        seen = {(kind, record_id)}
        row = self.parent(kind, record_id)
        while row:
            key = row["kind"], row["id"]
            if key in seen:
                raise ValidationError("Circular parent link")
            seen.add(key)
            result.append(row)
            row = self.parent(*key)
        return result

    def children(self, kind, record_id):
        self.get(kind, record_id)
        index = _children_index(self._read())
        return [self._tagged(*key) for key in index.get((kind, record_id), ())]

    def descendants(self, kind, record_id):
        """Depth-first, with ordered subitems before functions on each item."""
        self.get(kind, record_id)
        index = _children_index(self._read())
        seen = {(kind, record_id)}
        stack = list(reversed(index.get((kind, record_id), ())))
        result = []
        while stack:
            key = stack.pop()
            if key in seen:
                raise ValidationError("Circular parent link")
            seen.add(key)
            result.append(self._tagged(*key))
            stack.extend(reversed(index.get(key, ())))
        return result

    def search(self, kind=None, *, name=None, part_number=None, description=None,
               rating=None, exact=False, parent_id=_ALL_PARENTS, **ratings):
        """AND filters. Text ignores case. rating matches any initial or revised scale."""
        if type(exact) is not bool:
            raise ValidationError("exact must be a boolean")
        if kind is not None and kind not in _TABLES:
            raise ValidationError("Unknown record type")
        texts = {}
        for field, text in dict(name=name, part_number=part_number, description=description).items():
            if text is not None:
                if not isinstance(text, str) or not text.strip():
                    raise ValidationError(f"Expected nonempty text for {field}")
                texts[field] = text.casefold()
        scales = set(_SCALES) | {"revised_" + key for key in _SCALES}
        if ratings.keys() - scales:
            raise ValidationError("Unknown rating field")
        values = list(ratings.values())
        if rating is not None:
            values.append(rating)
        for value in values:
            if type(value) not in (int, float) or not math.isfinite(value):
                raise ValidationError("Expected a numeric rating")

        def matches(row):
            for field, text in texts.items():
                value = (row.get(field) or "").casefold()
                if text not in value or (exact and value != text):
                    return False
            if rating is not None and not any(row.get(key) == rating for key in scales):
                return False
            return all(row.get(key) == value for key, value in ratings.items())

        if parent_id is not _ALL_PARENTS and kind is None:
            raise ValidationError("Supply a record type for a parent-scoped search")
        rows = [dict(row, kind=k) for k in ([kind] if kind else _TABLES)
                for row in self._scope(k, parent_id) if matches(row)]
        if parent_id is not _ALL_PARENTS:
            rows.sort(key=lambda r: (r["position"] or 0, r["id"]))
        return rows

    def find_one(self, kind=None, **filters):
        results = self.search(kind, **filters)
        if not results:
            raise RecordNotFoundError("No matching record")
        if len(results) > 1:
            raise AmbiguousMatchError(f"Ambiguous search ({len(results)} matches)")
        return results[0]
