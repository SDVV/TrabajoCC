"""
Simulador de clics del sitio web de RetailSmart.
Publica eventos JSON en el topico de Pub/Sub "clickstream" para alimentar
el pipeline de streaming. Cerca del 3% de los mensajes sale con algun
defecto a proposito (JSON roto, campo faltante, precio negativo, tipo
desconocido) para demostrar que el pipeline los separa en la tabla de
errores en vez de romperse.

Uso (en Cloud Shell, con el entorno de Beam activado):
  python simulador_clicks.py --project grupo01-retailsmart-global \
      --eventos_por_segundo 5 --minutos 10
"""
import argparse
import json
import random
import time
import uuid
from datetime import datetime, timezone

from google.cloud import pubsub_v1

CATEGORIAS = ["Jeans", "Tops & Tees", "Sweaters", "Outerwear & Coats", "Shorts",
              "Dresses", "Accessories", "Swim", "Sleep & Lounge", "Active"]
PRECIO_BASE = {"Jeans": 55, "Tops & Tees": 25, "Sweaters": 60, "Outerwear & Coats": 120,
               "Shorts": 30, "Dresses": 70, "Accessories": 20, "Swim": 35,
               "Sleep & Lounge": 40, "Active": 45}
# Se mezclan nombres "crudos" (Brasil, España, USA) para que el pipeline los normalice
PAISES = ["Brasil", "United States", "USA", "United Kingdom", "España", "Germany",
          "France", "China", "Japan", "Australia", "Colombia", "Peru"]
DISPOSITIVOS = ["mobile", "desktop", "tablet"]
# Embudo: la mayoria solo mira, menos agregan al carrito, pocos compran
TIPOS = ["view"] * 80 + ["add_to_cart"] * 15 + ["purchase"] * 5


def evento_valido():
    categoria = random.choice(CATEGORIAS)
    return {
        "event_id": str(uuid.uuid4()),
        "ts": datetime.now(timezone.utc).isoformat(),
        "session_id": "s-" + uuid.uuid4().hex[:10],
        "user_id": str(random.randint(1, 50000)) if random.random() < 0.7 else None,
        "event_type": random.choice(TIPOS),
        "product_category": categoria,
        "price_usd": round(PRECIO_BASE[categoria] * random.uniform(0.6, 1.6), 2),
        "country": random.choice(PAISES),
        "device": random.choice(DISPOSITIVOS),
    }


def evento_defectuoso():
    ev = evento_valido()
    defecto = random.choice(["json_roto", "sin_campo", "precio_negativo", "tipo_raro"])
    if defecto == "json_roto":
        return json.dumps(ev)[:-7]  # JSON cortado
    if defecto == "sin_campo":
        ev.pop("event_type")
    elif defecto == "precio_negativo":
        ev["price_usd"] = -abs(ev["price_usd"])
    else:
        ev["event_type"] = "scroll"
    return json.dumps(ev)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--project", required=True)
    parser.add_argument("--topic", default="clickstream")
    parser.add_argument("--eventos_por_segundo", type=float, default=5)
    parser.add_argument("--minutos", type=float, default=10)
    args = parser.parse_args()

    publisher = pubsub_v1.PublisherClient()
    topico = publisher.topic_path(args.project, args.topic)
    fin = time.time() + args.minutos * 60
    enviados = defectuosos = 0
    print(f"Publicando en {topico} durante {args.minutos} min "
          f"(~{args.eventos_por_segundo} eventos/s). Ctrl+C para detener.")
    try:
        while time.time() < fin:
            if random.random() < 0.03:
                datos = evento_defectuoso()
                defectuosos += 1
            else:
                datos = json.dumps(evento_valido())
            publisher.publish(topico, datos.encode("utf-8"))
            enviados += 1
            if enviados % 100 == 0:
                print(f"  {enviados} eventos enviados ({defectuosos} con defecto a proposito)")
            time.sleep(1 / args.eventos_por_segundo)
    except KeyboardInterrupt:
        pass
    print(f"Listo: {enviados} eventos enviados, {defectuosos} con defecto a proposito.")


if __name__ == "__main__":
    main()
