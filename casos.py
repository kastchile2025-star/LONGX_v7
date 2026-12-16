"""
Cinco compras de Warren Buffett con sus números, sacadas del capítulo 8 de The Warren Buffett Way (Robert G. Hagstrom,
2.ª ed., 2005), para ver cómo se calcula un valor y comprobar la fórmula del buscador de oportunidades contra el libro.

Los montos van en millones de dólares. `libro` es el valor que da el libro para cada crecimiento de la primera etapa. Con
crecimiento constante el libro divide las ganancias por (tasa − crecimiento), sin hacerlas crecer el primer año; por eso
ahí la fórmula del panel da unos puntos más.

    .venv\\Scripts\\python.exe casos.py        # compara la fórmula del panel con cada valor del libro
"""
import oportunidades as op

CASOS = [
    {"nombre": "Coca-Cola", "anio": 1988, "base": 828, "tipo_base": "ganancias del dueño de 1988", "tasa": 0.09,
     "crecimiento": 0.15, "final": 0.05, "precio": 15100, "tipo_precio": "valor de mercado, 1988 y 1989",
     "libro": {0.15: 48377, 0.12: 38163, 0.10: 32497, 0.05: 20700}, "paginas": "140, 150 a 152, 159 y 160",
     "idea": "Las ganancias del dueño habían crecido 17,8 % al año desde 1981, así que el libro usa dos etapas: 10 años "
             "de crecimiento alto y después 5 %. Muchos pensaron que Buffett pagaba caro: 15 veces las utilidades y 5 "
             "veces el valor contable.",
     "leccion": "Hasta con 5 % de crecimiento valía más de lo que costaba. No compró barato por sus múltiplos, sino "
                "frente a lo que la empresa iba a ganar."},
    {"nombre": "Gillette", "anio": 1991, "base": 275, "tipo_base": "ganancias del dueño de 1990", "tasa": 0.09,
     "crecimiento": 0.12, "final": 0.05, "precio": 8030, "tipo_precio": "valor de mercado en febrero de 1991",
     "libro": {0.15: 16000, 0.12: 12600, 0.10: 10800, 0.07: 8500}, "paginas": "152, 153, 160 y 161",
     "idea": "Berkshire tenía acciones preferentes y debía decidir si quedarse con acciones comunes. Las ganancias del "
             "dueño crecían 16 % al año desde 1987, un periodo corto para confiarse.",
     "leccion": "Con 7 % de crecimiento, muy por debajo del que traía, el valor ya cubría el precio. El margen de "
                "seguridad está en que el negocio no tenga que salir perfecto."},
    {"nombre": "The Washington Post", "anio": 1973, "base": 13.3, "tipo_base": "utilidad neta de 1973", "tasa": 0.0681,
     "crecimiento": 0.03, "final": 0.03, "precio": 80, "tipo_precio": "valor de mercado en 1973",
     "libro": {0.03: 350, 0.0: 196}, "paginas": "153, 154 y 161",
     "idea": "En un diario, la inversión termina siendo igual a la depreciación, así que la utilidad neta sirve como "
             "ganancias del dueño. Como era casi un monopolio en su ciudad, podía subir sus precios 3 % sobre la inflación.",
     "leccion": "Sin crecer nada ya valía más del doble de lo que costaba. Con mejores márgenes, el libro llega a 485 "
                "millones: seis veces el precio."},
    {"nombre": "Wells Fargo", "anio": 1990, "base": 600, "tipo_base": "utilidad neta de 1989", "tasa": 0.09,
     "crecimiento": 0.0, "final": 0.0, "precio": 3000, "tipo_precio": "52 M de acciones a US$58",
     "libro": {0.0: 6600}, "paginas": "154 y 155",
     "idea": "Un banco no tiene ganancias del dueño como una fábrica: el libro lo valora por su utilidad, sin crecimiento. "
             "El mercado temía una ola de pérdidas inmobiliarias en California.",
     "leccion": "Buffett calculó el peor caso: si 10 % de los préstamos tuviera problemas y perdiera 30 % de su valor, "
                "el banco no ganaría ni perdería ese año. A fines de 1993 la acción valía US$137."},
    {"nombre": "Larson-Juhl", "anio": 2001, "base": 30.8, "tipo_base": "caja de operaciones de 2001", "tasa": 0.10,
     "crecimiento": 0.03, "final": 0.03, "precio": 223, "tipo_precio": "pagado por toda la empresa",
     "libro": {0.03: 440}, "paginas": "157 a 159",
     "idea": "Fabrica molduras para marcos de cuadros y entrega al día siguiente: las tiendas no cambian de proveedor "
             "aunque cueste más. Venía de dos años de ventas en baja, que Buffett consideró pasajeras. El cálculo es una "
             "estimación del autor del libro.",
     "leccion": "Una caída pasajera en un buen negocio es lo que crea el precio. Aquí la tasa es 10 %, la que usa "
                "Buffett cuando los bonos rinden poco: la misma que usa hoy el buscador."},
]


def comparar(caso):
    """[(crecimiento, valor según el libro, valor con la fórmula del panel)], del crecimiento más alto al más bajo."""
    return [(g, v, op.valor_dos_etapas(caso["base"], g, caso["tasa"], min(g, caso["final"])))
            for g, v in sorted(caso["libro"].items(), reverse=True)]


if __name__ == "__main__":
    for c in CASOS:
        for g, libro, panel in comparar(c):
            print(f"{c['nombre']:<20} {g:>5.0%}  libro {libro:>9,.0f}  panel {panel:>9,.0f}  {panel / libro - 1:+.1%}")
