import duckdb
import pytest

from webapp.data import import_ata_codes as ata


def test_s7_groups_are_disjoint():
    codes = [code for codes in ata.GROUPS.values() for code in codes.split()]
    assert len(codes) == len(set(codes))


def test_refresh_keeps_distinct_groups_and_other_operators(tmp_path, monkeypatch):
    path = tmp_path / "ata.csv"
    header = "ata_code,description,color,operator\n"
    path.write_text(header + "330,Wash,#abcdef,S7\n345,PALT,#ffffff,S7\n")
    database = str(tmp_path / "test.db")
    monkeypatch.setattr(
        ata, "connect_remote", lambda read_only: duckdb.connect(database)
    )
    monkeypatch.setattr(ata, "execute_remote", lambda db, sql: db.execute(sql))
    assert ata.import_codes(path) == 2
    with duckdb.connect(database) as db:
        db.execute("INSERT INTO ata_codes VALUES ('X','330','Other','#abc','Test')")
    path.write_text(header + '330,"Engine\'s wash, water",#000000,S7\n')
    assert ata.import_codes(path) == 1
    with duckdb.connect(database) as db:
        assert db.execute(
            "SELECT description, group_name FROM ata_codes ORDER BY operator, ata_code"
        ).fetchall() == [
            ("Engine's wash, water", "Промывки"),
            ("PALT", "Воздушные параметры"),
            ("Other", "Test"),
        ]


@pytest.mark.parametrize(
    "line", ["330,Duplicate,#aaa,S7", "330,Other,#aaa,X", "999,New,#aaa,S7"]
)
def test_invalid_dictionary_rejected_before_writing(tmp_path, line):
    path = tmp_path / "ata.csv"
    path.write_text(f"ata_code,description,color,operator\n330,Wash,#abc,S7\n{line}\n")
    with pytest.raises(ValueError):
        ata.read_codes(path)
