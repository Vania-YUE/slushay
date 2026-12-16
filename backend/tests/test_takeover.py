import pytest
from app.db import init_db, export_backup, restore_backup



def test_incomplete_restore_preserves_database(tmp_path):
    path = tmp_path / 'test.db'
    init_db(path)
    data = export_backup(path)
    assert 'ai_providers' not in data['tables']
    with pytest.raises(ValueError):
        restore_backup({'schema_version': 1, 'tables': {}}, path)
    assert export_backup(path)['tables'] == data['tables']

