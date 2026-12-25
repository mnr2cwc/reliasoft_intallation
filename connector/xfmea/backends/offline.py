"""Access snapshot reader and optional Jackcess store for staged copies."""
from ..exceptions import RecordNotFoundError, ValidationError
from ..services.schema import _assemble, _positive


def _project(conn, project_id):
    project = conn.execute("SELECT * FROM rsProject WHERE ProjectID=? AND IsDeleted=0",
                           (_positive(project_id),)).fetchone()
    if project is None:
        raise RecordNotFoundError("Project missing or deleted")
    if project["FMEAStructureTypeID"] != 1:
        raise ValidationError("This project reader requires effects before causes")
    return _assemble(project_id, conn.execute("SELECT * FROM fmAnalysis"),
                     lambda table, key: conn.execute(f"SELECT * FROM {table} ORDER BY Indx, {key}"))


def _write(db, name, values, row=None):
    """Bind each number with the Jet column's actual width."""
    import jpype as j
    table = db.getTable(name)
    types = dict(BYTE=j.JByte, INT=j.JShort, LONG=j.JInt, DOUBLE=j.JDouble, BOOLEAN=j.JBoolean)
    target = j.java.util.HashMap() if row is None else row
    for column, value in values.items():
        cast = types.get(str(table.getColumn(column).getType()))
        target.put(column, cast(value) if cast and value is not None else value)
    if row is None:
        table.addRowFromMap(target)
    else:
        table.updateRow(target)


class _JetStore:
    """Adapt the optional offline writer to the shared editor."""
    def __init__(self, db):
        import jpype as j
        self.db = db
        db.setEvaluateExpressions(False)
        self.timestamp = j.java.time.LocalDateTime.now(j.java.time.ZoneOffset.UTC).withNano(0)

    def getTable(self, name):
        return self.db.getTable(name)

    def write(self, name, values, row=None):
        _write(self.db, name, values, row)

    def references(self, table, column, ids):
        return any(row.get(column) in ids for row in self.getTable(table))

    def begin(self):
        # The offline editor already owns an isolated staging file.
        return False

    def delete(self, name, row):
        self.getTable(name).deleteRow(row)
