import urllib.error
import urllib.request
from pathlib import Path

arquivo = Path("historico_3meses/semana_01_2026-09-07_a_2026-09-13.json")
# Confira se no Node-RED vai o nome do arquivo no final da URL:
url = "https://6tpqksl2f2.execute-api.us-east-1.amazonaws.com/hmg/bucket-biofit/teste_semana_01.json"

linhas = []
with arquivo.open("r", encoding="utf-8") as f:
    f.readline()
    for _ in range(1000):
        linhas.append(f.readline().rstrip(",\n"))

payload_teste = ("[" + ",".join(linhas) + "]").encode("utf-8")
req = urllib.request.Request(
    url,
    data=payload_teste,
    headers={"Content-Type": "application/json"},
    method="PUT",  # <--- alterado para PUT
)

try:
    with urllib.request.urlopen(req) as resp:
        print("Status:", resp.status, "| Resposta:", resp.read().decode("utf-8"))
except urllib.error.HTTPError as e:
    print("Status:", e.code, "| Motivo AWS:", e.read().decode("utf-8"))