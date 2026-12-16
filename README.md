# LongX — Modelo econométrico BTC vs. Fed, Tesoro y liquidez

**Rol:** econometrista financiero y analista cuantitativo (Quant) especializado en activos digitales y macroeconomía de EE. UU.

**Objetivo:** hacer un análisis integral y construir un modelo econométrico en vivo en Python para estudiar y proyectar el precio de Bitcoin (BTC) en función de:

- la política monetaria de la Reserva Federal (Fed),
- la curva de bonos del Tesoro de EE. UU.,
- la liquidez global.

El trabajo se organiza en los 6 módulos siguientes.

---

## 1. Relación macroeconómica, correlación (%) y elasticidad

- Analizar la relación estructural entre BTC y las subidas y bajadas de tasas de la Fed.
- Distinguir la correlación lineal de corto plazo (diaria/mensual) de la correlación en ciclos de mediano y largo plazo, y explicar el papel de las expectativas ya descontadas frente a las sorpresas monetarias.
- Determinar y justificar si BTC es elástico o inelástico frente a los movimientos de tasas y liquidez, incluido el efecto amplificador de los ETF al contado.
- Presentar una tabla histórica con la respuesta de BTC en los principales ciclos de la Fed desde 2020 hasta hoy.

## 2. Curva de bonos del Tesoro (5 años y 10 años)

- Incorporar los rendimientos de los bonos de EE. UU. a 5 años (5Y) y 10 años (10Y).
- Explicar los dos regímenes de correlación entre BTC y el bono a 10 años:
  1. **Régimen de tasa libre de riesgo / liquidez:** correlación negativa o freno estructural.
  2. **Régimen de riesgo fiscal / cobertura frente a deuda soberana:** correlación positiva.
- Para evitar multicolinealidad, descomponer la curva en:
  - **nivel** de mediano plazo: 5Y,
  - **pendiente / prima por plazo:** spread 10Y − 5Y,
  - y usar la volatilidad de bonos (**índice MOVE**) como variable de control.

## 3. Expectativas del mercado (CME FedWatch Tool)

- Presentar el cuadro actualizado de probabilidades implícitas del CME FedWatch Tool para las próximas reuniones del FOMC (probabilidad de −25 pb, 0 pb, +25 pb, +50 pb).
- Integrar esas probabilidades en el modelo mediante la tasa esperada ponderada por probabilidad:

  $$E[\Delta r_t] = \sum_k P_{k,t}\,\Delta r_k$$

  separando el **efecto anticipación** del **efecto sorpresa** del día del anuncio.

## 4. Arquitectura de 3 modelos econométricos complementarios

Formular matemáticamente cada modelo y explicar para qué sirve:

1. **ARDL-ECM (log-lineal):** elasticidades de largo plazo, efectos rezagados (lags) y velocidad de convergencia al equilibrio. Variables: BTC, bono 5Y, spread 10Y−5Y, liquidez M2, DXY, flujos ETF y expectativas de la Fed.
2. **ARIMAX-GARCH(1,1):** retornos de corto plazo y bandas de volatilidad condicional (±1σ) alrededor de las reuniones del FOMC y de los datos de inflación.
3. **Markov-Switching (2 regímenes):** el cambio de signo en la sensibilidad de BTC a las tasas según el estado del mercado.

## 5. Ventana histórica y criterios metodológicos

- Ventana principal de calibración: **2020 – actualidad** (era institucional de BTC).
- Explicar por qué los datos previos a 2020 distorsionan la elasticidad frente a la Fed.
- Explicar cómo tratar la muestra más corta de los ETF al contado (desde enero de 2024).

## 6. Implementación en Python con datos en vivo

Script completo, limpio y ejecutable (`yfinance`, `pandas`, `numpy`, `statsmodels`, `matplotlib`) que:

- Descargue datos **en vivo** sin API keys:
  - `BTC-USD` desde Yahoo Finance,
  - `DGS5`, `DGS10`, `DGS2`, `FEDFUNDS` y `M2SL` desde los CSV públicos de FRED.
- Use el diferencial `DGS2 − FEDFUNDS` como proxy en vivo de las expectativas de la Fed, y permita ingresar a mano un parámetro de probabilidad FedWatch (0 % a 100 %).
- Estime el modelo ARDL sobre la ventana 2020–actualidad e imprima el resumen estadístico.
- Proyecte el precio de BTC a 12 meses en 3 escenarios:
  - **Base:** FedWatch actual,
  - **Alcista:** pausa o recortes,
  - **Bajista:** endurecimiento prolongado,
- y genere un gráfico claro con el histórico reciente y las tres curvas proyectadas.

---

## Uso

Script: [modelo_btc_macro.py](modelo_btc_macro.py).

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe modelo_btc_macro.py
# Con tus propias probabilidades FedWatch (en %, por cambio en pb; el "=" es obligatorio):
.\.venv\Scripts\python.exe modelo_btc_macro.py --fedwatch="-25:0,0:13,25:87,50:0" --fecha-fedwatch=2026-12-15
# Pruebas automáticas (menos de un minuto, sin internet):
.\.venv\Scripts\python.exe -m unittest
```

**Panel web local** ([app.py](app.py)): abre http://localhost:8501 en una pantalla de inicio para elegir qué analizar. El menú de arriba cambia de página en cualquier momento.

- **Inversión** ([app_pages/inversion.py](app_pages/inversion.py)), con seis secciones:
  - **S&P 500:** precio con SMA50/200 y cruces; **¿Está caro?**, con el CAPE, las acciones sobre el PIB, la ventaja sobre los bonos y qué pasó después de comprar a cada precio; **Plazos y simulador**, con la probabilidad de ganarle a la inflación según los años invertidos y cuánto tendrías hoy con aportes mensuales y comisión; e **Historia**, con el rendimiento por año y los mercados bajistas desde 1954.
  - **Empresas:** el buscador de **Oportunidades** que aplica las leyes de Buffett, un **comparador** de hasta 5 empresas, **Mi lista** para seguir tus tesis y **Estrategia** para comparar una cartera simulada con el S&P 500 de retorno total. La ficha de cada empresa y la de cada seleccionada muestran también **qué dicen los bancos y qué ha pasado**.
  - **Warren Buffett:** sus leyes, cinco **casos del libro** con los cálculos interactivos, resultados de Berkshire frente al S&P 500 desde 1965 (tabla oficial del último informe anual), buscador en las cartas, los informes y el libro, y enlaces a cada original.
  - **Benjamin Graham:** sus 7 criterios de *El inversor inteligente*, qué empresas los cumplen, en qué se parece y en qué difiere de Buffett, y un buscador en el libro.
  - **Portafolio:** ambas carteras tienen un resumen en USD y CLP, operaciones y ajustes. El resumen actualiza las cotizaciones cada minuto y coteja los datos del corredor con el registro. La columna **Criterios Buffett** ([panel_criterios.py](panel_criterios.py)) dice cuántas pruebas de Oportunidades pasa cada empresa; las que no están entre las descargadas se miden con sus informes 10-K, que se bajan de la SEC una vez al día. Los fondos no se miden.
  - **Novedades:** qué cambió en las empresas: informes, hechos relevantes, pruebas de Buffett y Graham, precios y noticias, con una alerta temprana del último trimestre. Se llena con la revisión diaria, descrita más abajo.
- **BTC** ([app_pages/btc.py](app_pages/btc.py)): el panel del modelo, descrito más abajo.

**Base de datos de Berkshire** ([berkshire.py](berkshire.py)): descarga de berkshirehathaway.com las cartas a los accionistas (desde 1977) y los informes anuales completos (desde 1995; el sitio no publica los anteriores). Quedan en `datos/berkshire/`, fuera de git: los originales en `cartas/` e `informes/`, y el texto de cada página en `berkshire.db` (SQLite con búsqueda de texto completo). La primera descarga tarda unos minutos y ocupa unos 80 MB; después solo baja lo que falte. También se puede hacer desde el panel, en Documentos → "Buscar documentos nuevos".

```powershell
.\.venv\Scripts\python.exe berkshire.py
```

La misma base guarda libros en PDF que tengas, para buscarlos junto a las cartas. El PDF se copia a `datos/berkshire/libros/` y no se sube a git, porque estos libros tienen derechos de autor. Así se agregó *The Warren Buffett Way* (Robert G. Hagstrom, 2.ª ed., 2005):

```powershell
.\.venv\Scripts\python.exe berkshire.py --libro "C:\ruta\The-Warren-Buffett-Way.pdf" --titulo "The Warren Buffett Way (Robert G. Hagstrom, 2.ª ed.)" --anio 2005
```

**Leyes de Warren Buffett** ([leyes.py](leyes.py)): 18 leyes en 5 grupos (el negocio, los números, los directivos, el precio y la conducta del inversor). Cada ley trae qué dice, citas textuales de las cartas y del libro con su traducción, y cómo se comprueba: con una prueba automática del buscador de oportunidades o con preguntas para responder a mano. Las citas se ubican en la base al mostrarlas, así cada una enlaza a su página. `python leyes.py` revisa que todas estén textuales en su documento. Se armaron con búsquedas de texto completo y la lectura de los pasajes encontrados y de los capítulos centrales del libro, no con una lectura completa de los 80 documentos.

**Criterios de Benjamin Graham** ([graham.py](graham.py), [panel_graham.py](panel_graham.py)): los 7 que *El inversor inteligente* pide al inversor defensivo (capítulo 14). Son de Graham, no de Buffett: se muestran aparte y no cambian las pruebas, el valor, Oportunidades ni la Estrategia.

| Criterio de Graham | Qué pide | Cómo lo mide LongX | Página del PDF |
|---|---|---|---|
| 1. Tamaño suficiente | Ventas ≥ US$100 M, o activos ≥ US$50 M en servicios públicos (dólares de 1972) | Con la inflación: US$810 M y US$405 M. En las financieras, los activos | 344 |
| 2. Finanzas sólidas | Activo corriente ≥ 2 veces el pasivo corriente y deuda de largo plazo ≤ capital de trabajo; en servicios públicos, deuda ≤ 2 veces el patrimonio | Balance del último informe anual. No se aplica a las financieras | 344 |
| 3. Ganancias estables | Alguna ganancia en cada uno de los últimos 10 años | Utilidad neta | 344 |
| 4. Dividendos | Sin interrupción por 20 años | Años calendario seguidos con algún pago | 344 |
| 5. Ganancias que crecen | Al menos un tercio más por acción en 10 años | Promedio de los 3 últimos años frente a los 3 primeros | 344 |
| 6. Precio / ganancia | Hasta 15 veces la ganancia promedio de 3 años | Cotización de hoy | 344 |
| 7. Precio / patrimonio | Hasta 1,5 veces; o más, si el producto con el criterio 6 no pasa de 22,5 | Cotización de hoy | 345 |

- **Quién dice qué:** cada criterio separa lo que pide Graham, lo que actualizó su comentarista Jason Zweig en 2003 y lo que adapta LongX. Las citas llevan la página y `python graham.py` revisa que estén textuales.
- **Una errata del libro:** en el criterio 5 la traducción dice «durante los tres últimos años», pero la página siguiente habla de la última década y Zweig lo mide a diez años. Se usan diez.
- **Datos:** los balances de todas las empresas se piden juntos a la SEC (frames) y los dividendos a Yahoo Finance. Se renuevan desde la sección o con `python graham.py` (unos 3 minutos); los balances se renuevan también al actualizar un grupo de empresas. Lo que falta se muestra como «sin dato» y no cuenta como cumplido.
- **El libro** tiene derechos de autor: está solo en este equipo, en la base de Berkshire. Sin él, la sección funciona igual, pero sin el buscador ni la revisión de citas.

```powershell
.\.venv\Scripts\python.exe berkshire.py --libro "C:\ruta\El inversor inteligente.pdf" --titulo "El inversor inteligente (Benjamin Graham, con comentarios de Jason Zweig)" --anio 2007
```

**Revisión diaria** ([actualizacion.py](actualizacion.py), [novedades.py](novedades.py), [panel_novedades.py](panel_novedades.py)): en vez de bajar todo de nuevo, pregunta a la SEC qué empresas presentaron algo y actualiza solo esas. Un día típico, de las 2.500 empresas, unas 7 presentan informe trimestral, 1 el anual y 75 un hecho relevante.

```powershell
.\.venv\Scripts\python.exe actualizacion.py                     # revisa ahora
.\.venv\Scripts\python.exe actualizacion.py --programar 08:00   # la deja programada todos los días en Windows
.\.venv\Scripts\python.exe actualizacion.py --quitar            # quita la tarea programada
```

1. **Documentos:** la lista trimestral de la SEC (`form.gz`), que llega con un día de atraso. Las empresas del portafolio, de Mi lista y las oportunidades se consultan además una por una, para ver lo presentado el mismo día.
2. **Cifras:** con cada 10-K o 10-Q nuevo se renuevan los estados financieros, la utilidad de 12 meses y los balances de esa empresa. Si la SEC todavía no publica sus cifras como datos, queda pendiente y se reintenta hasta por 10 días.
3. **Precios:** se agregan los cierres que faltan. Si los precios nuevos no calzan con los guardados (una división de acciones), se baja completa la historia de esa empresa. Solo se guardan sesiones cerradas.
4. **Índices:** quién entra y sale del S&P 500, 400 y 600, y hasta 15 empresas nuevas por día en «Otras cotizadas».
5. **Comparación:** evalúa a todas con los supuestos de fábrica y compara con la revisión anterior (`foto.parquet`). Si una prueba cambia solo por el precio, se cuenta una vez al mes.
6. **Noticias:** solo del portafolio, la lista y las oportunidades. Primero la prensa en español (Google News) y, si no hay o limita las consultas, Yahoo Finance en inglés.
7. **Aviso de Windows** ([tarea_windows.py](tarea_windows.py)): uno solo, con lo importante de las empresas propias, y nunca dos veces por lo mismo.

Si una fuente falla, se conservan los datos anteriores y lo pendiente se retoma en la revisión siguiente; si la SEC pide una pausa (403 o 429), no se insiste. Nunca corren dos revisiones a la vez. Los cortes ya registrados de la Estrategia no cambian. Todo queda en `datos/novedades/`, fuera de git: `registro.txt` guarda qué hizo cada revisión.

**Buscador de oportunidades** ([oportunidades.py](oportunidades.py)): aplica a las empresas del S&P 500 las leyes que se miden con números, sobre 10 años de estados financieros de los informes 10-K:

| Prueba | Criterio | Ley |
|---|---|---|
| Ganó todos los años | Utilidad neta positiva cada año | 4 |
| ROE | Promedio ≥ 20 % y ningún año < 15 % (la prueba de la carta de 1987) | 5 |
| Margen | Margen neto promedio ≥ la mediana de su sector | 3 |
| Poca deuda | Deuda de largo plazo ≤ 3 años de utilidad (umbral propio: Buffett no dio un número) | 6 |
| Ganancias del dueño | Utilidad + depreciación − inversión en activos fijos, positivas y crecientes | 7 |
| Regla del dólar | El valor de mercado subió al menos lo retenido (utilidad − dividendos) | 8 |
| No diluye | Igual o menos acciones que al inicio (ajustado por splits) | 10 |
| Margen de seguridad | Precio al menos 25 % bajo el valor calculado (ajustable) | 12 |

El valor son las ganancias del dueño descontadas en dos etapas, como en el libro: 10 años al crecimiento histórico (con tope, 10 % por defecto) y después un crecimiento final (3 % por defecto). La tasa es la del bono del Tesoro a 10 años, o 10 % si rinde menos de 7 % (la regla del libro). `python casos.py` comprueba la fórmula contra los 12 valores que calcula el libro.

- **Financieras:** los bancos, aseguradoras y gestoras se miden aparte con 4 pruebas (ganó todos los años, ROE, regla del dólar y no diluye), y su valor es la utilidad dividida por la tasa, sin crecimiento, como el libro valora a Wells Fargo. Los medios de pago, las bolsas y los corredores de seguros se miden como las demás. Las inmobiliarias quedan fuera.
- **Ficha de cada empresa:** además de las pruebas, muestra qué crecimiento descuenta el precio (la misma fórmula al revés) y el valor por acción con otros crecimientos y tasas.
- **A qué se dedica:** las empresas de [presentacion/empresas.json](presentacion/empresas.json) tienen una descripción escrita a partir de sus informes a la SEC. Las demás usan la de Yahoo Finance, traducida en tu computador por [traduccion.py](traduccion.py) y rotulada «Traducción automática al español»: se entiende, pero puede traer términos técnicos mal traducidos. La primera vez descarga el modelo de Argos (87 MB) en `datos/cache/traduccion/`; después traduce sin internet. Los sectores y las industrias se muestran en español con [nombres_es.py](nombres_es.py); los datos guardan el nombre original.
- **Bancos y eventos** ([analistas.py](analistas.py)): precio objetivo y calificación de cada banco frente al precio y al valor calculado, consenso, próximos resultados, hechos relevantes informados a la SEC (8-K) y noticias. Es opinión de terceros: no entra en las pruebas, ni en el valor, ni en la estrategia. Yahoo tarda en publicar las notas nuevas, así que las de los últimos 60 días se completan con los titulares que siguen un formato fijo («Wells Fargo maintains Hubbell at Equal-Weight, lowers price target to $463 from $525»); puede faltar alguna. Se consulta una vez cada 6 horas por empresa. Si una fuente falla, el resto se muestra igual.
- **Avisos de cambio:** si las acciones según Yahoo difieren más de 25 % de las del último informe, hubo una fusión, escisión o emisión, y las cifras antiguas no representan a la empresa de hoy.
- **Compra acordada** ([acuerdos.py](acuerdos.py)): una empresa que está siendo comprada puede parecer barata, pero su precio ya lo fija la oferta. Una vez al día se busca en el índice de formularios de la SEC quién presentó documentos de fusión y se lee el contrato (8-K) para saber si es la comprada o la compradora y cuánto se paga por acción. Las compradas salen de Oportunidades y llevan un aviso en las tablas y en la ficha. Si un precio casi no se mueve durante 20 ruedas y no hay contrato, queda «Por confirmar». Puede faltar alguna (extranjeras sin 8-K, fusiones entre iguales con una sociedad nueva). La Estrategia no usa este dato. Al abrir el panel se revisan hasta 25 empresas; `python acuerdos.py` las revisa todas (unos 3 minutos la primera vez).
- **Reorganizaciones:** Exxon, BlackRock, APA, Marvell, Texas Pacific Land y Bunge cambiaron de número en la SEC; su historia anterior se suma con `CIK_ANTERIORES`. Si otra empresa aparece sin historia, agrégala ahí.

Es un filtro para decidir qué estudiar, no una recomendación: los datos XBRL pueden tener errores, y lo que no se mide con números (entender el negocio, el foso, los directivos) se revisa con las preguntas de cada ley. La descarga tarda unos 3 minutos y queda en `datos/oportunidades/`, fuera de git; también se puede hacer o renovar desde el panel.

```powershell
.\.venv\Scripts\python.exe oportunidades.py
```

Si una empresa no responde, se mantienen sus datos anteriores. Si falla más del 10 %, se descarta la descarga completa y queda la copia que había.

**Empresas fuera del S&P 500**: incluye integrantes del **S&P MidCap 400** y **S&P SmallCap 600** ([indices_empresas.py](indices_empresas.py)) y otras acciones de NYSE y Nasdaq con capitalización superior a US$1.000 millones ([empresas_extra.py](empresas_extra.py)). El buscador reúne los datos por símbolo y emisor. Las pruebas usan como referencia las medianas sectoriales del S&P 500. En **Empresas → Oportunidades**, usa **Universo de empresas** para filtrar o **Actualizar datos de empresas** para renovar un grupo. **Ir a una empresa** también acepta tickers que se consultan en el momento.

```powershell
.\.venv\Scripts\python.exe empresas_extra.py
```

- **Aparecen, pero no se miden:** las que llevan menos de 5 años informando (SpaceX entró a la bolsa en junio de 2026 y todavía no presenta un informe anual), las extranjeras que presentan el 20-F o el 40-F (TSMC, ASML, Novo Nordisk) y las inmobiliarias. La ficha explica el motivo.
- **Sector:** el oficial (GICS) para las de los índices S&P 400 y 600, y el de Yahoo Finance para las demás.
- La **Estrategia** sigue eligiendo solo entre las del S&P 500: cambiar su universo haría incomparables los cortes ya guardados.

**Valuación y plazos del mercado** ([mercado.py](mercado.py)): usa los datos mensuales de Robert Shiller desde 1871 (precio, dividendos, utilidades, inflación y CAPE) y, de FRED, el valor de las acciones y el PIB. Quedan en `datos/mercado/` y se renuevan cada 7 días. Los precios de Shiller son promedios del mes, así que suavizan las caídas cortas, y los periodos de 10 o 20 años se superponen: hay pocos casos independientes.

**Lista de seguimiento** ([lista.py](lista.py)): se guarda en `datos/lista/lista.json`, solo en este equipo. Cópiala si cambias de computador.

**Carteras** ([portafolio.py](portafolio.py)): las bases SQLite quedan en `datos/portafolio/`. En **Operaciones → Respaldo y exportación** puedes descargar un JSON restaurable de la cartera seleccionada y un CSV del historial. La restauración requiere confirmación y reemplaza los datos de esa cartera. **Deshacer eliminación** recupera la última operación o posición eliminada.

**Efectivo y divisiones de acciones:** el *efectivo informado* de Ajustes vale para el momento en que se guarda (o para el cierre de la fecha del balance, si es anterior); las operaciones posteriores lo suman o lo restan. Si una empresa divide sus acciones después de tu compra, el resumen lo avisa con los datos de Yahoo Finance y ofrece registrar la **División**: cambia la cantidad de acciones, no el costo ni el efectivo. Yahoo también informa algunas escisiones como divisiones, así que conviene compararla con el corredor antes de confirmarla. En el CSV, la columna `acciones` de una división lleva las que quedan por cada una (2 en una 2 por 1).

En **Operaciones → Importar CSV** puedes descargar la plantilla, revisar las coincidencias y confirmar la carga. Las fechas usan `AAAA-MM-DD` con hora opcional (`AAAA-MM-DDTHH:MM`). Los tipos son `Compra`, `Venta`, `Dividendo`, `Aporte` y `Retiro`. Los aportes y retiros dejan `ticker` vacío. `precio_usd` y `comision_usd` van en dólares. Si `moneda` es `CLP`, `importe` va en pesos y `tipo_cambio` indica los CLP por USD de esa operación. Para distinguir operaciones iguales, usa la referencia única del corredor. Un saldo inicial de cero corresponde a carteras cuyo primer aporte ya está registrado como movimiento.

### Estrategia de acciones

En **Inversión → Empresas → Estrategia**, el modo **Seguimiento** registra el universo y las métricas que LongX tenía al tomar el corte. Admite un corte por mes y conserva el primero que se registra. El corte usa el último cierre completo de los datos descargados de Oportunidades. Registra el corte y actualiza los cierres a medida que transcurre el seguimiento. El informe empieza al cierre de la siguiente sesión y se puede exportar con sus datos y reglas.

La cartera simulada elige empresas con siete pruebas medibles, al menos seis aprobadas y al menos 25 % de margen de seguridad. La valoración usa la tasa del 10 %, crecimiento inicial de hasta 10 % y terminal de 3 %. Se ordenan por margen, calidad y símbolo, con un peso del 10 % por empresa, hasta diez posiciones y hasta tres por sector al rebalancear. Los puestos sin cubrir quedan en efectivo, con rendimiento cero. Se cobra el 0,10 % sobre cada compra o venta. Si falta un corte, se conservan las posiciones y el informe indica los meses sin corte. La comparación supone dividendos reinvertidos, sin impuestos ni aportes adicionales. El índice bruto `^SP500TR` representa una inversión del 100 % en acciones, por lo que la diferencia también refleja el efectivo de la estrategia. La rotación suma compras y ventas sobre el patrimonio previo a cada rebalanceo y la caída máxima se mide con cierres diarios.

El modo **Prueba histórica** permite usar datos que estaban disponibles en cada fecha. Requiere dos CSV, con fechas `AAAA-MM-DD` y punto decimal. Usa un identificador estable por valor en ambos archivos. Una empresa que cambia de símbolo conserva el mismo identificador. Los datos actuales descargados por Oportunidades sirven para registrar cortes desde hoy.

| Archivo | Columnas y datos requeridos |
|---|---|
| Cortes | `fecha,cierre_datos,ticker,sector,calidad,medibles,margen_seguridad,apta`. Incluye todo el universo que integraba el índice en cada corte con una sola clase de acción por empresa, sectores de la época y evaluaciones calculadas exclusivamente con publicaciones disponibles entonces. Usa un corte por mes, `margen_seguridad` como decimal (vacío si falta) y `apta=1` para una empresa no financiera con datos y acciones conciliados. En las demás usa `apta=0`. |
| Precios | `fecha,ticker,ajustado,baja`. Incluye `^SP500TR` para todas las sesiones desde el primer corte o un cierre previo, y el cierre ajustado por dividendos y splits para las posiciones, aun si salen del índice mientras están en cartera. Usa `baja=1` en la fecha y el valor final de liquidación, en la misma escala que los precios previos. Usa cero como precio final en pérdidas totales, y `baja=0` en las demás filas. |

El importador comprueba fechas, duplicados y cotizaciones necesarias para ejecutar y valorar las posiciones. La procedencia de los integrantes históricos, las versiones de los estados financieros y los ajustes por eventos corporativos depende de la fuente de los archivos. La simulación se detiene si falta un cierre de una posición.

```powershell
.\.venv\Scripts\python.exe estrategia.py capturar
.\.venv\Scripts\python.exe estrategia.py actualizar
.\.venv\Scripts\python.exe estrategia.py informe
.\.venv\Scripts\python.exe estrategia.py informe --cortes cortes.csv --precios precios.csv --salida informe-historico.zip
```

El seguimiento se guarda en `datos/estrategia/`. El ZIP incluye cortes, cierres ajustados, selección, patrimonio diario, operaciones, métricas y reglas. Guarda esa carpeta si cambias de equipo.

La presentación del último corte se descarga desde **Estrategia**. Incluye una diapositiva por empresa con su negocio, gráficos, motivo de selección, riesgo a revisar y fuentes públicas. Para generarla, ejecuta `.\.venv\Scripts\python.exe presentacion_empresas.py`. Las fichas permiten ver el objetivo fechado de JP Morgan y filtrar las notas por banco.

**¿Resiste la selección?** Debajo de las elegidas, una tabla repite el cálculo del corte con supuestos más exigentes: sin ganancias atípicas (la utilidad de los últimos tres años se limita a 1,5 veces el margen neto habitual) y con crecimiento de hasta 5 %. También compara la utilidad de los últimos 12 meses, que sale de los informes trimestrales 10-Q, con la del último informe anual. Es informativa: no cambia las reglas ni la selección.

**Empresas que dejaron de cotizar:** si compran, fusionan o liquidan una elegida, regístrala ahí con el último día y lo recibido por acción. Queda en `datos/estrategia/bajas.csv` y la simulación pasa ese monto a efectivo. Si a Yahoo le falta el cierre de hasta tres sesiones, la actualización llega hasta la última sesión completa.

### Página BTC

Muestra los resultados del modelo en el navegador. Las probabilidades FedWatch se calculan con los futuros de fondos federales; en la barra lateral puedes pasar a **Manuales** y escribir las tuyas.

- **Arriba**, los indicadores del día (con la tendencia de los últimos meses), las tarjetas de los 3 escenarios y el gráfico principal de la proyección. Si en el backtest la proyección falla más que suponer que el precio no cambia, un aviso lo dice sobre las tarjetas.
- **¿Se va cumpliendo?** El control sobre el gráfico elige el mes desde el que se proyectó. Con el mes actual, el gráfico compara el precio diario con la trayectoria y su banda ±1σ. Con un mes anterior, muestra qué proyectaba el modelo entonces frente a lo que pasó, más una línea con la macro que realmente ocurrió.
- **Pestañas**: Seguimiento (precisión del backtest, comparada con no usar el modelo), Macro y Fed, Modelos, Técnico y ciclo, y Análogos. La salida de texto completa está al final, en una sección desplegable.

Todos los gráficos son interactivos (Apache ECharts, en [graficos_interactivos.py](graficos_interactivos.py)):

- al pasar el cursor se lee cada línea en ese día;
- un clic en la leyenda muestra u oculta cada serie;
- con la rueda del mouse o la barra inferior se acerca un tramo;
- el botón "Show data" de la barra del gráfico muestra los datos como tabla.

El panel guarda la proyección de cada día en `datos/seguimiento/proyecciones.csv`. Si recalculas varias veces el mismo día, queda la última. Cuando ese mes de ancla pasa a ser un mes anterior, el control muestra la proyección guardada en lugar de la del backtest.

**Proyección fijada:** la primera vez que se abre el panel, fija la proyección de ese día en `datos/seguimiento/proyeccion_fijada.csv`. La sección "Seguimiento diario de la proyección fijada" compara cada cierre diario de BTC con esa proyección: trayectorias, banda ±1σ, error frente a la Base y escenario más cercano. Suma una fila por día durante los 12 meses y guarda la tabla en `datos/seguimiento/seguimiento_fijada.csv`. La proyección no cambia cuando cierra un mes ni al mover los controles; para reemplazarla, usa el botón "Fijar la proyección de hoy".

Con probabilidades manuales de una reunión que ya pasó, el panel avisa y no guarda la proyección del día.

**Zona de compra de BTC** ([zona_compra.py](zona_compra.py)): abre la página con velas de Binance (BTCUSDT) y el Fibonacci entre el doble piso de 2023 ($24.800) y el máximo histórico. No depende del modelo, así que se ve mientras el resto carga. Sigue una regla por etapas: BTC toca la zona de $35.000 a $37.000, cierra una vela de 4 horas por encima y lleva 48 horas sin un mínimo nuevo. Al confirmarse quedan fijos la entrada, el stop (3 % bajo el mínimo) y los objetivos (niveles 0,786 y 0,75). Vence a los 30 días. La zona, el piso y la fecha desde la que se vigila se cambian en **Niveles**. Con la página abierta, avisa cada cambio de etapa.

La regla se probó el 16-12-2026 sobre las veces que BTC perforó su mínimo de 60, 90 o 180 días desde 2017 y lo recuperó: ganó el doble de lo arriesgado antes de tocar el stop entre el 54 % y el 88 % de las veces (hace falta más del 33 %). Son de 8 a 26 casos según el plazo, y la prueba no usó el Fibonacci ni estos objetivos: orienta, no garantiza.

**BTC actual vs. el mercado bajista de 2022:** sección con el precio en tiempo real. Arriba, un ticker de Coinbase (BTC-USD; si no responde, Binance BTC-USDT) se renueva cada 3 segundos. Muestra el cambio y el rango de 24 h y la distancia al piso y al rebote del v3. Bajo el ticker, el botón **Alerta** fija una zona de precio (por defecto $56.000 – $57.000). Mientras BTC esté dentro de esa zona aparece un aviso amarillo sobre el ticker. Al entrar en ella sale también una notificación en la esquina, como mucho una cada 15 minutos. Si BTC pasa por encima de la zona, aparece un aviso azul. La alerta solo funciona con la página abierta. Los gráficos y los cálculos se renuevan cada 60 segundos con ese mismo precio. Las velas de 1 minuto de Yahoo dan el minigráfico de 24 h y el respaldo si los exchanges no responden. BTC actual se dibuja en velas de 4 h (UTC, con el precio en vivo al final); 2022 y los caminos proyectados, en cierres diarios. Los cálculos usan cierres diarios en los dos ciclos. El gráfico, en escala logarítmica, muestra BTC desde el ATH del ciclo, 2022 alineado por su ATH y dos caminos que seguiría BTC desde hoy si repitiera 2022:
- **Misma caída:** parte del primer día en que 2022 había caído lo mismo que hoy desde su ATH.
- **Forma más parecida:** parte del día cuyos 90 días previos más se parecen a los últimos 90 días de hoy.

Cada camino marca las fechas de sus caídas de 15 % o más y su mínimo. Las tablas listan los precios mínimos y las fechas posibles de caídas. Se puede comparar con 2018 y ajustar la duración y la profundidad de las caídas: como en 2022, al ritmo medido de este ciclo o a mano. Son analogías con un solo ciclo, no pronósticos (`comparar_con_ciclo` en el modelo).

Debajo, el **v2** desplaza 2022 en el tiempo para que una de sus capitulaciones quede unos días antes de hoy. Las capitulaciones son sus peores días, una por episodio: LUNA, 3AC/Celsius, FTX… 2022 se reescala para coincidir con el precio de ahora:
- Antes de hoy, su camino se superpone al de BTC, para ver si la caída previa calza.
- Después de hoy, es lo que seguiría si se repitiera, con las caídas, el mínimo y su fecha.

Por defecto usa la capitulación más fuerte y el desfase (0 a 21 días) que mejor calza con los últimos 90 días. Se puede elegir otra capitulación, "Mejor calce" o un desfase fijo. Una tabla compara el calce de todas las capitulaciones candidatas (`alinear_capitulacion` en el modelo).

El **v3** supone que la caída de estos días fue una capitulación: el piso ya está y BTC rebota hasta un objetivo (por defecto $56.500, el medio de 56-57k). El fondo de una capitulación de 2022 se pone sobre el piso de BTC: por defecto el del 18-06-2022, tras la caída más fuerte. Las variaciones de 2022 se escalan, en logaritmo, para que su primer rebote llegue justo al objetivo. Desde ahí, la línea sigue lo que hizo 2022 después de ese fondo:
- El piso automático es el precio más bajo de los últimos 14 días: mínimos de las velas de 1 h de Yahoo y precio minuto a minuto.
- El piso, el objetivo, el fondo de 2022 y la duración (× la de 2022) se pueden cambiar.
- Muestra el rebote, la vuelta hacia abajo, si el camino rompe el piso y cuándo, y el mínimo en 12 meses. Si pasa la fecha del rebote sin que BTC llegue al objetivo, avisa que va atrasado.
- Una tabla compara qué fondo de 2022 sostiene el piso y cuál no (`rebote_desde_piso` en el modelo).

El color principal y la paleta de los gráficos, una para el modo claro y otra para el oscuro, están en [.streamlit/config.toml](.streamlit/config.toml). Si los cambias, reinicia el panel.

```powershell
.\.venv\Scripts\streamlit.exe run app.py --server.port 8501
```

El panel solo se abre desde este equipo. Para usarlo también desde otros equipos de tu red, quita `address` en [.streamlit/config.toml](.streamlit/config.toml) y reinícialo.

**Probabilidades FedWatch:** se calculan en cada corrida con los futuros de fondos federales a 30 días y el método de CME. Si falta algún dato, el script y el panel avisan y usan las de respaldo, `FEDWATCH_PCT` y `FEDWATCH_FECHA`, al inicio del script. Puede pasar el día siguiente a una reunión, mientras FRED publica la tasa nueva. Cuando las escribes tú, con `--fedwatch` o en el panel, se avisa si tienen más de 7 días o si ya pasó la reunión para la que eran. Si no suman 100 %, el script se detiene y el panel las reescala.

`FOMC_FECHAS` llega hasta noviembre de 2027; cuando la Fed publique el calendario de 2028, agrega esas fechas.

### Fuentes de datos (sin API keys)

| Fuente | Series |
|---|---|
| Yahoo Finance | `BTC-USD`, `DX-Y.NYB` (DXY), `^MOVE` y los futuros de fondos federales a 30 días (`ZQ`, un contrato por mes) |
| FRED (CSV público) | `DGS2`, `DGS5`, `DGS10`, `FEDFUNDS`, `DFEDTARU` (techo de la tasa objetivo), `DFF` (tasa efectiva de cada día), `M2SL` |
| ALFRED (vintages de `CPIAUCSL`) | Fechas de publicación del IPC, con caché en `datos/cache/fechas_ipc.csv`. La primera corrida tarda unos 20 minutos, porque ALFRED demora cerca de 10 segundos por consulta; se guarda mes a mes, así que se puede interrumpir. Si falla algún mes, usa el día 12 y lo vuelve a buscar en la corrida siguiente. |
| Yahoo Finance (página Inversión) | `^GSPC` (S&P 500), `^VIX` |
| berkshirehathaway.com | Cartas a los accionistas e informes anuales de Berkshire |
| shillerdata.com (Robert Shiller) | Precio, dividendos, utilidades, IPC, bono a 10 años y CAPE mensuales desde 1871 |
| Wikipedia | Listas del S&P 500, S&P MidCap 400 y S&P SmallCap 600, con sectores GICS y CIK donde esté disponible |
| SEC EDGAR (`companyfacts`, sin clave) | Estados financieros anuales de los informes 10-K (XBRL) |
| Yahoo Finance (Empresas) | Precios diarios, splits y valor de mercado de las empresas del S&P 500; acciones en circulación de las que no las informan a la SEC |
| Yahoo Finance (bancos y eventos) | Notas de los bancos, consenso, próximos resultados, resultados publicados y noticias de cada empresa |
| Google News (RSS, sin clave) | Titulares de los últimos 60 días con cambios de precio objetivo y, en la revisión diaria, prensa en español de los últimos 3. Si limita las consultas, quedan solo las notas de Yahoo |
| SEC EDGAR (`submissions`, sin clave) | Hechos relevantes (8-K) de los últimos 12 meses y documentos nuevos de las empresas propias |
| SEC EDGAR (`full-index`, sin clave) | Lista diaria de documentos presentados, para la revisión diaria y los acuerdos de compra |
| FRED (página Inversión) | `DGS10`, para la tasa de descuento; `NCBEILQ027S` y `GDP`, para las acciones sobre el PIB |
| Farside (página pública) | Flujos netos diarios de los ETF de BTC al contado, con caché diaria en `datos/cache/` |

### Qué calcula

| Módulo | Implementación |
|---|---|
| 1 · Correlación y ciclos | Correlación con BTC a 3 horizontes (diaria, mensual y 12 meses) y tabla de ciclos de la Fed desde 2020, armada a partir de `DFEDTARU` (`salidas/ciclos_fed.csv`) |
| 2 · Curva y MOVE | Nivel 5Y + spread 10Y−5Y en el largo plazo; Δ log MOVE como control de corto plazo |
| 3 · FedWatch | Probabilidades que descuentan los futuros de fondos federales, para la próxima reunión y para los 12 meses siguientes; E[Δr] = Σ P·Δr; estudio de eventos FOMC que separa anticipación (Δ 2Y en los 20 días previos) de sorpresa (Δ 2Y el día de la decisión), y reacción esperada de BTC para cada resultado posible |
| 4a · ARDL-ECM | Rezagos elegidos por BIC; velocidad de ajuste α, vida media, bounds test de Pesaran, elasticidades de largo plazo (método delta) y brecha frente al equilibrio |
| 4b · ARX-GARCH(1,1) | Diario, t de Student, con exógenas (Δ10Y, DXY, MOVE) y variables ficticias de FOMC e IPC. *Variance targeting* en la proyección y recargo de varianza en los días de evento. La banda de la proyección usa solo datos hasta el mes de ancla |
| 4c · Markov-Switching | Mensual, con constante y beta frente al 10Y conmutadas y varianza común. Semilla fija para que sea reproducible |
| 5 · Muestra ETF | Los flujos de ETF van en un modelo auxiliar sobre el residuo del ECM, solo desde 2024. Al proyectar solo se conoce el flujo del mes anterior, así que entra en la proyección si por sí solo anticipa el precio (p < 0,10) |
| 6 · Proyección | 12 meses, 3 escenarios, anclada en el último mes completo; se descartan el día y el mes en curso. Si el M2 de ese mes todavía no se publica, se estima con su crecimiento de los 3 meses anteriores |
| 7 · Cruce de la muerte | SMA50 < SMA200. Entra en el ECM (estado al cierre del mes anterior) y en el GARCH (estado del día anterior, en la media), y ajusta las bandas según el régimen. En la proyección es **endógeno**: se recalcula sobre la trayectoria de cada escenario hasta que converge. Incluye un estudio de todos los cruces desde 2015 (`salidas/cruces_sma.csv`), cada uno etiquetado con su fase del ciclo de 4 años |
| 8 · Ciclo de 4 años | Ciclos de halving a halving, con el máximo (buscado en los 24 meses posteriores al halving), el mínimo posterior (confirmado cuando BTC sube más de 50 % desde él) y la duración de cada fase. Variables: ATH acumulado, caída desde el ATH, SMA de 200 semanas, mes del ciclo y `bajista_cal` (1 en los meses 18-30 desde el halving, por calendario). `bajista_cal` entra en el ECM como control y en la proyección; el script también estima el ECM **sin** ella y muestra las dos proyecciones (`salidas/ecm_sensibilidad_ciclo.csv`) |
| 9 · Fondo del ciclo | Niveles de referencia para el mínimo del ciclo en curso: caída desde el ATH como en 2016 y 2020 y su extrapolación, SMA de 200 semanas (tocarla o perforarla como en mínimos anteriores), ATH del ciclo anterior como soporte, mínimos de las trayectorias del ECM y banda −1σ. Da la zona central (cuartiles de los métodos históricos) y la ventana por calendario (meses del ATH al mínimo en ciclos anteriores) (`salidas/fondo_ciclo.csv`) |
| 10 · Análogos históricos | "La historia no se repite, pero rima": busca los momentos anteriores más parecidos a hoy y muestra qué hizo BTC después (30 a 365 días, caída y subida máximas, y qué hizo la Fed en los 6 meses siguientes). Usa tres criterios: (1) **estado del mercado**, con 11 variables estandarizadas (caída desde el máximo de 2 años, BTC vs. SMA200, SMA50 vs. SMA200, retornos a 30 y 180 días, volatilidad, mes del ciclo, cambio de la Fed en 12 meses, 2Y menos la Fed, cambio del 10Y y del DXY en 6 meses); (2) **forma de los últimos 180 días** de log-precio, solo con tramos de correlación ≥ 0,5 y comparada con un camino plano; (3) **reloj del ciclo**, es decir, la misma distancia desde el ATH y desde el halving. Solo busca antes del ATH del ciclo en curso y toma un análogo por episodio (`salidas/analogos.csv`, `salidas/analogos.png`) |
| 11 · Seguimiento | ¿Se va cumpliendo la proyección? Backtest de los últimos 24 meses: al cierre de cada mes se re-estiman el ECM, el modelo de ETF y el GARCH solo con los datos de entonces y se proyecta 12 meses (base con la macro sin cambios, porque no hay FedWatch histórico). Mide el error típico y lo compara con el de suponer que el precio no cambia, cuántos cierres caen dentro de la banda ±1σ (lo esperable es ~68 %) y cuántas veces acierta la dirección, y repite la proyección con la macro que realmente ocurrió para separar el error del modelo del de los supuestos (`salidas/seguimiento_backtest.csv`) |

Salidas en `salidas/`: `modelo_btc_macro.png` (panel de 6 gráficos), `analogos.png` (análogos, 4 paneles), `ciclos_fed.csv`, `cruces_sma.csv`, `fondo_ciclo.csv`, `ecm_sensibilidad_ciclo.csv`, `seguimiento_backtest.csv`, `analogos.csv` y `resumen.json` (cifras clave de la corrida).

### Limitaciones conocidas

- **Precisión:** en el backtest de 24 meses, la proyección Base falla más que suponer que el precio no cambia. A 12 meses, su error típico fue de 49 %, frente a 27 %, y aun con la macro que realmente ocurrió fue de 38 % (corrida del 15-12-2026). Sirve para comparar escenarios, no para anticipar el precio.
- **Muestra corta:** 2020–hoy da unas 80 observaciones mensuales. Varios coeficientes de largo plazo (M2, DXY, 5Y) tienen errores grandes, y los escenarios extremos dependen de ellos.
- **Supuestos de escenario:** los cambios mensuales de cada escenario (`ESCENARIOS`) son supuestos fijados a mano, no salen del modelo.
- **M2:** se publica con casi un mes de atraso y después se revisa. El backtest usa las cifras de hoy, ya revisadas, que entonces no se conocían.
- **Probabilidades FedWatch:** los futuros solo dan la tasa promedio esperada. Para convertirla en probabilidades se supone que cada reunión mueve la tasa en pasos de 25 pb y que las decisiones son independientes entre sí.
- **Flujos ETF:** el efecto del mismo mes es fuerte, pero también refleja flujos que siguen al precio; no es causal.
- **Markov-Switching:** con esta muestra solo identifica un régimen de beta positiva (2020–2021). No clasifica 2025–2026 como régimen aparte, aunque la correlación móvil sea positiva.
- **Cruce de la muerte:** es una señal construida con el propio precio. En el ECM y el GARCH su efecto no es significativo, y en el historial desde 2015 los resultados posteriores son mixtos.
- **Bounds test:** el `bounds_test()` de statsmodels ignora los regresores fijos (MOVE, cruce), así que el F de Pesaran se calcula como test de Wald sobre el modelo completo.
- **Variable de ciclo:** con `bajista_cal` el F de Pesaran baja a la zona inconclusa (≈3,1 frente a ≈4,7 sin ella), la elasticidad a M2 sube mucho y la proyección base cambia de signo (≈+33 % con ciclo frente a ≈−11 % sin él a 12 meses, corrida del 15-12-2026), porque la ventana bajista vale 0 en los meses proyectados. Usar las dos filas de la tabla de sensibilidad, no una sola cifra.
- **Fondo del ciclo:** son analogías con 2-3 ciclos completos; las caídas decrecientes y la SMA de 200 semanas son regularidades empíricas, no leyes.
- **Análogos:** con 3 ciclos completos hay pocos episodios independientes, y los métodos se solapan (el mismo episodio puede aparecer en varios). Los análogos por estado del mercado empiezan en sep-2016, porque la caída desde el máximo de 2 años necesita 2 años de datos y Yahoo arranca en sep-2014. Con una ventana de 365 días casi ningún tramo supera a un camino plano; por eso la forma se compara en 180 días. Sirven para encuadrar escenarios, no como probabilidades.
- **Sorpresa monetaria:** se mide con el bono a 2 años, que reacciona menos que 1 a 1 a la tasa de la Fed. La escala es aproximada.
