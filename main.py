import json
import os
import threading
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer

MARGEM_MINIMA_LUCRO_USD = float(os.getenv("MARGEM_MINIMA_LUCRO_USD", "0.30"))
MAX_LUCRO_ESTIMADO_USD = float(os.getenv("MAX_LUCRO_ESTIMADO_USD", "1.50"))
MAX_CUSTO_OPERACAO_USD = float(os.getenv("MAX_CUSTO_OPERACAO_USD", "0.20"))
RESERVA_MINIMA_ETH_USD = float(os.getenv("RESERVA_MINIMA_ETH_USD", "2.00"))
MAX_FALHAS_SEM_LUCRO_COFRE = int(os.getenv("MAX_FALHAS_SEM_LUCRO_COFRE", "2"))
BLOQUEIO_MINUTOS = int(os.getenv("BLOQUEIO_MINUTOS", "180"))

MODO_REAL = os.getenv("MODO_REAL", "false").lower() == "true"
CONFIRMAR_REAL = os.getenv("CONFIRMAR_REAL", "false").lower() == "true"

lock_dados = threading.Lock()
painel_dados = {
    "status": "Inicializando modo protegido...",
    "vitorias_reais": 0,
    "sem_lucro_comprovado": 0,
    "gas_total_usd": 0.0,
    "perda_dia_usd": 0.0,
    "circuit_breaker": False,
    "cofres_monitorados": 134,
    "operacoes": [],
}


def registrar_operacao(cofre: str, resultado: str, lucro_usd: float, detalhes: str, gas_real_usd: float = 0.0):
    hora = datetime.now().strftime("%H:%M:%S")
    with lock_dados:
        painel_dados["operacoes"].insert(0, {
            "hora": hora,
            "cofre": cofre,
            "resultado": resultado,
            "lucro": f"${lucro_usd:.4f}",
            "detalhes": detalhes,
        })
        painel_dados["operacoes"] = painel_dados["operacoes"][:60]
        if gas_real_usd > 0:
            painel_dados["gas_total_usd"] = round(painel_dados["gas_total_usd"] + gas_real_usd, 4)
        if lucro_usd < 0:
            painel_dados["perda_dia_usd"] = round(painel_dados["perda_dia_usd"] + abs(lucro_usd), 4)


HTML_PAINEL = """<!DOCTYPE html>
<html lang="pt-BR">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>BASE M2M ARENA</title>
  <style>
    body { margin: 0; font-family: Arial, sans-serif; background: #14171f; color: #eef2f7; padding: 20px; }
    .top-banner { background: #1e2330; border: 1px solid #2d3548; border-radius: 10px; padding: 12px 16px; margin-bottom: 16px; color: #b9c3d4; }
    .grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 12px; margin-bottom: 18px; }
    .card { background: #1e2330; border: 1px solid #2d3548; border-radius: 10px; padding: 14px; }
    .label { font-size: 12px; color: #9aa6bc; margin-bottom: 6px; }
    .val { font-size: 24px; font-weight: bold; }
    .green { color: #2ecc71; }
    .amber { color: #f5b041; }
    .red { color: #ff5c5c; }
    table { width: 100%; border-collapse: collapse; background: #1e2330; border-radius: 10px; overflow: hidden; }
    th, td { padding: 10px 12px; text-align: left; border-bottom: 1px solid #2b3244; font-size: 13px; }
    th { background: #252c3c; color: #aeb9cf; }
  </style>
</head>
<body>
  <h2>⚡ BASE M2M ARENA</h2>
  <div class="top-banner" id="status-banner">Inicializando modo protegido...</div>
  <div class="grid">
    <div class="card"><div class="label">Vitórias reais</div><div class="val green" id="vitorias">0</div></div>
    <div class="card"><div class="label">Sem lucro comprovado</div><div class="val amber" id="sem-lucro">0</div></div>
    <div class="card"><div class="label">Gas total</div><div class="val" id="gas-total">$0.0000</div></div>
    <div class="card"><div class="label">Perda do dia</div><div class="val red" id="perda-dia">$0.0000</div></div>
    <div class="card"><div class="label">Circuit Breaker</div><div class="val green" id="cb">OFF</div></div>
    <div class="card"><div class="label">Cofres monitorados</div><div class="val" id="cofres">134</div></div>
  </div>
  <h3>Operações</h3>
  <table>
    <thead>
      <tr><th>Hora</th><th>Cofre</th><th>Resultado</th><th>Lucro</th><th>Detalhes</th></tr>
    </thead>
    <tbody id="tabela-ops"></tbody>
  </table>
  <script>
    async function atualizar() {
      try {
        const res = await fetch('/api/status', { cache: 'no-store' });
        const data = await res.json();
        document.getElementById('status-banner').textContent = data.status;
        document.getElementById('vitorias').textContent = data.vitorias_reais;
        document.getElementById('sem-lucro').textContent = data.sem_lucro_comprovado;
        document.getElementById('gas-total').textContent = '$' + Number(data.gas_total_usd || 0).toFixed(4);
        document.getElementById('perda-dia').textContent = '$' + Number(data.perda_dia_usd || 0).toFixed(4);
        const cbEl = document.getElementById('cb');
        cbEl.textContent = data.circuit_breaker ? 'ON' : 'OFF';
        cbEl.className = 'val ' + (data.circuit_breaker ? 'red' : 'green');
        document.getElementById('cofres').textContent = data.cofres_monitorados;
        const tbody = document.getElementById('tabela-ops');
        tbody.innerHTML = (data.operacoes || []).map(op =>
          `<tr><td>${op.hora}</td><td>${op.cofre}</td><td>${op.resultado}</td><td>${op.lucro}</td><td>${op.detalhes}</td></tr>`
        ).join('');
      } catch (e) {}
    }
    atualizar();
    setInterval(atualizar, 3000);
  </script>
</body>
</html>
"""


class PainelHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/health":
            execucao_ativa = MODO_REAL and CONFIRMAR_REAL and not painel_dados["circuit_breaker"]
            payload = {
                "ok": True,
                "modo_real": MODO_REAL,
                "confirmar_real": CONFIRMAR_REAL,
                "execucao_real_ativa": execucao_ativa,
                "max_falhas_sem_lucro_cofre": MAX_FALHAS_SEM_LUCRO_COFRE,
                "bloqueio_minutos": BLOQUEIO_MINUTOS,
                "circuit_breaker": painel_dados["circuit_breaker"],
            }
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(json.dumps(payload).encode("utf-8"))
        elif self.path == "/api/status":
            with lock_dados:
                payload = dict(painel_dados)
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(json.dumps(payload).encode("utf-8"))
        else:
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(HTML_PAINEL.encode("utf-8"))

    def log_message(self, format, *args):
        pass


def iniciar_servidor_web():
    porta = int(os.getenv("PORT", "10000"))
    servidor = HTTPServer(("0.0.0.0", porta), PainelHandler)
    servidor.serve_forever()


if __name__ == "__main__":
    threading.Thread(target=iniciar_servidor_web, daemon=True).start()
