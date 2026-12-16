"""Pruebas de la traducción de descripciones y de los nombres en español, sin internet ni el modelo."""

import re
import unittest

import nombres_es
import oportunidades as op
import traduccion


def traducir(texto, respuestas=None, marcas=()):
    """Traduce con un modelo de mentira: devuelve la respuesta indicada o, si no hay, el mismo texto entre corchetes."""
    vistos = []

    def frases(textos):
        vistos.extend(textos)
        return [(respuestas or {}).get(t, f"[{t}]") for t in textos]

    return traduccion.traducir(texto, frases, lambda palabra: palabra in marcas), vistos


class Traduccion(unittest.TestCase):
    def test_traduce_por_partes_lo_separado_con_punto_y_coma(self):
        texto = "It sells pumps; heaters; and Filters. It was founded in 1990."
        resultado, vistos = traducir(texto, {"It sells pumps": "Vende bombas.", "heaters": "Calefactores",
                                             "and Filters.": "y filtros.", "It was founded in 1990.": "Se fundó en 1990."})
        self.assertEqual(vistos, ["It sells pumps", "heaters", "and Filters.", "It was founded in 1990."])
        self.assertEqual(resultado, "Vende bombas; calefactores; y filtros. Se fundó en 1990.")

    def test_no_corta_en_las_abreviaturas_de_empresas(self):
        _, vistos = traducir("Acme Inc. sells tools in the U.S. market. It has stores.")
        self.assertEqual(vistos, ["Acme Inc. sells tools in the U.S. market.", "It has stores."])

    def test_repite_por_mitades_una_frase_que_perdio_texto(self):
        larga = ("The company sells industrial pumps and valves to large refineries, "
                 "repairs engines for ships and locomotives in several countries.")
        primera, segunda = larga.split(", ", 1)
        resultado, vistos = traducir(larga, {larga: "Vende bombas.",
                                             primera: "Vende bombas y válvulas industriales a grandes refinerías.",
                                             segunda: "Repara motores de barcos y locomotoras en varios países."})
        self.assertIn(segunda, vistos)
        self.assertEqual(resultado, "Vende bombas y válvulas industriales a grandes refinerías, "
                                    "repara motores de barcos y locomotoras en varios países.")

    def test_protege_las_marcas_que_el_modelo_convierte_en_otra_palabra(self):
        texto = "Dupixent treats asthma."
        resultado, _ = traducir(texto, {texto: "El disimulo trata el asma.",
                                        "«Dupixent» treats asthma.": "«Dupixent» trata el asma."}, marcas={"Dupixent"})
        self.assertEqual(resultado, "Dupixent trata el asma.")

    def test_un_texto_sin_traducir_no_se_muestra_como_espanol(self):
        texto = "It sells pumps."
        self.assertEqual(traducir(texto, {texto: texto})[0], "")

    def test_los_giros_se_simplifican_antes_de_traducir(self):
        _, vistos = traducir("It sells AI-driven tools in the United States and internationally.")
        self.assertEqual(vistos, ["It sells artificial intelligence tools in the United States and in other countries."])


class Nombres(unittest.TestCase):
    def test_industria_sin_notas_al_pie_y_con_los_guiones_de_yahoo(self):
        self.assertEqual(nombres_es.industria("Building Products[5]"), "Productos para la construcción")
        self.assertEqual(nombres_es.industria("Banks - Regional"), "Bancos regionales")
        self.assertEqual(nombres_es.industria("Algo Nuevo"), "Algo Nuevo")
        self.assertIsNone(nombres_es.industria(None))

    def test_todo_sector_usado_tiene_nombre_en_espanol(self):
        for sector in (*op.SECTORES_YAHOO.values(), *op.SECTORES_EXCLUIDOS, op.SECTOR_FINANCIERO):
            self.assertIn(sector, nombres_es.SECTORES)

    def test_los_nombres_no_traen_espacios_sobrantes(self):
        for ingles, espanol in {**nombres_es.SECTORES, **nombres_es.INDUSTRIAS}.items():
            self.assertEqual((ingles.strip(), espanol.strip()), (ingles, espanol))
            self.assertFalse(re.search(r"\s{2,}", espanol))


if __name__ == "__main__":
    unittest.main()
