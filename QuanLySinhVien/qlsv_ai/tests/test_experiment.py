"""Script thực nghiệm UCI chạy được trên tệp CSV cùng định dạng (dữ liệu giả lập, không cần Internet)."""
import random

from experiments import thuc_nghiem_uci as exp

HEADER = ["school", "sex", "age", "studytime", "failures", "absences", "G1", "G2", "G3"]


def _fake_csv(path, n=120):
    rnd = random.Random(1)
    lines = [";".join(HEADER)]
    for _ in range(n):
        ab = rnd.gauss(11, 3)
        g1 = max(0, min(20, round(ab + rnd.gauss(0, 1.5))))
        g2 = max(0, min(20, round(g1 + rnd.gauss(0, 1.5))))
        g3 = max(0, min(20, round(g2 + rnd.gauss(0, 1.5))))
        lines.append(";".join(map(str, ["GP", "F", 17, rnd.randint(1, 4), rnd.choice([0, 0, 0, 1, 2]),
                                        rnd.randint(0, 20), g1, g2, g3])))
    path.write_text("\n".join(lines), encoding="utf-8")


def test_experiment_runs_on_csv(tmp_path, monkeypatch):
    p = tmp_path / "student-mat.csv"
    _fake_csv(p)
    monkeypatch.setattr(exp, "OUT", str(tmp_path / "out.md"))
    data = exp.load(str(p))
    res = exp.evaluate(data["student-mat.csv"], folds=3)
    assert [s["key"] for s in res["stages"]] == ["dau_ky", "co_g1", "co_g1_g2"]
    # Có thêm điểm thành phần thì sai số phải giảm
    assert res["stages"][2]["reg"][0]["mae"] < res["stages"][0]["reg"][0]["mae"]
    out = exp.report({"student-mat.csv": res}, str(p))
    text = open(out, encoding="utf-8").read()
    assert "UCI Student Performance" in text and "| MAE |" in text
