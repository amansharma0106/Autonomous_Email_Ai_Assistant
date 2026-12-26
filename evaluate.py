"""Score the model against hand-labelled emails: python evaluate.py"""
import json

from app import config, google_clients, llm

model = llm.get_llm()
gmail = google_clients.FakeGmail()
rows = json.loads((config.ROOT / "sample_data" / "emails.json").read_text(encoding="utf-8"))
score = {"category": 0, "intent": 0}
for row in rows:
    result = model.analyze(gmail.get(row["id"]))
    for field in score:
        got, want = getattr(result, field), row["expected"][field]
        score[field] += got == want
        if got != want:
            print(f"MISS {row['id']} {field}: got {got}, expected {want}")
print(f"Model: {type(model).__name__}")
for field, hits in score.items():
    print(f"{field} accuracy: {hits}/{len(rows)}")
