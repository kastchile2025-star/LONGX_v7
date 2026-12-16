"""Nombres en español de los sectores e industrias que las fuentes (GICS y Yahoo Finance) entregan en inglés.

Los datos guardan el nombre original, que es la clave de los cálculos (medianas por sector, sectores excluidos, máximo por
sector de la estrategia). Estas funciones solo se usan para mostrarlo."""

import re

SECTORES = {
    "Communication Services": "Servicios de comunicación",
    "Consumer Discretionary": "Consumo discrecional",
    "Consumer Staples": "Consumo básico",
    "Energy": "Energía",
    "Financials": "Finanzas",
    "Health Care": "Salud",
    "Industrials": "Industria",
    "Information Technology": "Tecnología de la información",
    "Materials": "Materiales",
    "Real Estate": "Sector inmobiliario",
    "Utilities": "Servicios públicos",
}

_INDUSTRIAS = """
Advertising|Publicidad
Advertising Agencies|Agencias de publicidad
Aerospace & Defense|Aeroespacial y defensa
Agricultural & Farm Machinery|Maquinaria agrícola
Agricultural Inputs|Insumos agrícolas
Agricultural Products & Services|Productos y servicios agrícolas
Air Freight & Logistics|Carga aérea y logística
Airlines|Aerolíneas
Airports & Air Services|Aeropuertos y servicios aéreos
Alternative Carriers|Operadores alternativos de telecomunicaciones
Aluminum|Aluminio
Apparel Manufacturing|Fabricación de ropa
Apparel Retail|Tiendas de ropa
Apparel, Accessories & Luxury Goods|Ropa, accesorios y artículos de lujo
Application Software|Software de aplicaciones
Asset Management|Gestión de activos
Asset Management & Custody Banks|Gestión de activos y bancos de custodia
Auto & Truck Dealerships|Concesionarios de autos y camiones
Auto Manufacturers|Fabricantes de automóviles
Auto Parts|Autopartes
Automobile Manufacturers|Fabricantes de automóviles
Automotive Parts & Equipment|Autopartes y equipos para automóviles
Automotive Retail|Venta de autos y repuestos
Banks—Diversified|Bancos diversificados
Banks—Regional|Bancos regionales
Beverages—Brewers|Cerveceras
Beverages—Non-Alcoholic|Bebidas sin alcohol
Beverages—Wineries & Distilleries|Viñas y destilerías
Biotechnology|Biotecnología
Broadcasting|Radio y televisión
Broadline Retail|Comercio minorista general
Building Materials|Materiales de construcción
Building Products|Productos para la construcción
Building Products & Equipment|Productos y equipos para la construcción
Business Equipment & Supplies|Equipos e insumos para empresas
Cable & Satellite|Cable y satélite
Capital Markets|Mercados de capitales
Cargo Ground Transportation|Transporte terrestre de carga
Casinos & Gaming|Casinos y juegos de azar
Chemicals|Productos químicos
Coal & Consumable Fuels|Carbón y combustibles
Coking Coal|Carbón para acero
Commercial & Residential Mortgage Finance|Financiamiento hipotecario
Commercial Printing|Imprenta comercial
Commodity Chemicals|Químicos básicos
Communication Equipment|Equipos de comunicaciones
Communications Equipment|Equipos de comunicaciones
Computer & Electronics Retail|Tiendas de computación y electrónica
Computer Hardware|Equipos de computación
Confectioners|Golosinas y chocolates
Conglomerates|Conglomerados
Construction & Engineering|Construcción e ingeniería
Construction Machinery & Heavy Transportation Equipment|Maquinaria de construcción y equipo de transporte pesado
Construction Materials|Materiales de construcción
Consulting Services|Servicios de consultoría
Consumer Electronics|Electrónica de consumo
Consumer Finance|Crédito de consumo
Consumer Staples Merchandise Retail|Supermercados y tiendas de productos básicos
Copper|Cobre
Credit Services|Servicios de crédito
Data Center REITs|Inmobiliarias de centros de datos (REIT)
Data Processing & Outsourced Services|Procesamiento de datos y servicios externalizados
Department Stores|Grandes tiendas
Diagnostics & Research|Diagnóstico e investigación
Discount Stores|Tiendas de descuento
Distillers & Vintners|Destilerías y viñas
Distributors|Distribuidores
Diversified Banks|Bancos diversificados
Diversified Capital Markets|Mercados de capitales diversificados
Diversified Chemicals|Químicos diversificados
Diversified Financial Services|Servicios financieros diversificados
Diversified Metals & Mining|Metales y minería diversificados
Diversified REITs|Inmobiliarias diversificadas (REIT)
Diversified Support Services|Servicios de apoyo diversificados
Drug Manufacturers—General|Farmacéuticas
Drug Manufacturers—Specialty & Generic|Farmacéuticas de especialidad y genéricos
Education & Training Services|Educación y capacitación
Education Services|Servicios educativos
Electric Utilities|Electricidad
Electrical Components & Equipment|Componentes y equipos eléctricos
Electrical Equipment & Parts|Equipos y piezas eléctricas
Electronic Components|Componentes electrónicos
Electronic Equipment & Instruments|Equipos e instrumentos electrónicos
Electronic Gaming & Multimedia|Videojuegos y multimedia
Electronic Manufacturing Services|Fabricación de electrónica para terceros
Electronics & Computer Distribution|Distribución de electrónica y computación
Engineering & Construction|Ingeniería y construcción
Entertainment|Entretenimiento
Environmental & Facilities Services|Servicios ambientales y de instalaciones
Farm & Heavy Construction Machinery|Maquinaria agrícola y de construcción
Farm Products|Productos agrícolas
Fertilizers & Agricultural Chemicals|Fertilizantes y químicos agrícolas
Financial Conglomerates|Conglomerados financieros
Financial Data & Stock Exchanges|Bolsas y datos financieros
Financial Exchanges & Data|Bolsas y datos financieros
Food Distribution|Distribución de alimentos
Food Distributors|Distribuidores de alimentos
Food Retail|Supermercados
Footwear|Calzado
Footwear & Accessories|Calzado y accesorios
Furnishings, Fixtures & Appliances|Muebles, artefactos y electrodomésticos
Gambling|Apuestas
Gas Utilities|Gas por red
Gold|Oro
Grocery Stores|Supermercados
Health Care Distributors|Distribuidores de productos de salud
Health Care Equipment|Equipos médicos
Health Care Facilities|Hospitales y clínicas
Health Care REITs|Inmobiliarias de salud (REIT)
Health Care Services|Servicios de salud
Health Care Supplies|Insumos médicos
Health Care Technology|Tecnología para la salud
Health Information Services|Servicios de información de salud
Healthcare Plans|Seguros de salud
Heavy Electrical Equipment|Equipos eléctricos pesados
Home Furnishings|Muebles y artículos para el hogar
Home Improvement Retail|Tiendas de mejoramiento del hogar
Homebuilding|Construcción de viviendas
Homefurnishing Retail|Tiendas de muebles y decoración
Hotel & Resort REITs|Inmobiliarias de hoteles (REIT)
Hotels, Resorts & Cruise Lines|Hoteles, resorts y cruceros
Household & Personal Products|Productos para el hogar y cuidado personal
Household Appliances|Electrodomésticos
Household Products|Productos para el hogar
Housewares & Specialties|Artículos para el hogar
Human Resource & Employment Services|Recursos humanos y empleo
IT Consulting & Other Services|Consultoría informática y otros servicios
Independent Power Producers & Energy Traders|Generadores de electricidad y comercializadores de energía
Industrial Conglomerates|Conglomerados industriales
Industrial Distribution|Distribución industrial
Industrial Gases|Gases industriales
Industrial Machinery & Supplies & Components|Maquinaria, insumos y componentes industriales
Industrial REITs|Inmobiliarias industriales (REIT)
Information Technology Services|Servicios informáticos
Infrastructure Operations|Operación de infraestructura
Insurance Brokers|Corredores de seguros
Insurance—Diversified|Seguros diversificados
Insurance—Life|Seguros de vida
Insurance—Property & Casualty|Seguros generales
Insurance—Reinsurance|Reaseguros
Insurance—Specialty|Seguros especializados
Integrated Freight & Logistics|Carga y logística integradas
Integrated Oil & Gas|Petróleo y gas integrados
Integrated Telecommunication Services|Telecomunicaciones integradas
Interactive Home Entertainment|Videojuegos
Interactive Media & Services|Medios y servicios interactivos
Internet Content & Information|Contenido e información en internet
Internet Retail|Comercio electrónico
Internet Services & Infrastructure|Servicios e infraestructura de internet
Investment Banking & Brokerage|Banca de inversión y corretaje
Leisure|Ocio
Leisure Facilities|Centros de ocio
Leisure Products|Artículos de ocio
Life & Health Insurance|Seguros de vida y salud
Life Sciences Tools & Services|Instrumentos y servicios para ciencias de la vida
Lodging|Hotelería
Lumber & Wood Production|Madera
Luxury Goods|Artículos de lujo
Managed Health Care|Seguros de salud
Marine Shipping|Transporte marítimo
Marine Transportation|Transporte marítimo
Medical Care Facilities|Hospitales y clínicas
Medical Devices|Dispositivos médicos
Medical Distribution|Distribución de productos médicos
Medical Instruments & Supplies|Instrumentos e insumos médicos
Metal Fabrication|Productos de metal
Metal, Glass & Plastic Containers|Envases de metal, vidrio y plástico
Mortgage Finance|Financiamiento hipotecario
Mortgage REITs|Fondos hipotecarios (REIT)
Motorcycle Manufacturers|Fabricantes de motocicletas
Movies & Entertainment|Cine y entretenimiento
Multi-Family Residential REITs|Inmobiliarias de departamentos (REIT)
Multi-Sector Holdings|Sociedades de inversión en varios sectores
Multi-Utilities|Servicios públicos combinados
Multi-line Insurance|Seguros de varios ramos
Office REITs|Inmobiliarias de oficinas (REIT)
Office Services & Supplies|Servicios e insumos de oficina
Oil & Gas Drilling|Perforación de petróleo y gas
Oil & Gas E&P|Exploración y producción de petróleo y gas
Oil & Gas Equipment & Services|Equipos y servicios para petróleo y gas
Oil & Gas Exploration & Production|Exploración y producción de petróleo y gas
Oil & Gas Integrated|Petróleo y gas integrados
Oil & Gas Midstream|Transporte y almacenamiento de petróleo y gas
Oil & Gas Refining & Marketing|Refinación y venta de combustibles
Oil & Gas Storage & Transportation|Transporte y almacenamiento de petróleo y gas
Other Industrial Metals & Mining|Otros metales industriales y minería
Other Precious Metals & Mining|Otros metales preciosos y minería
Other Specialized REITs|Otras inmobiliarias especializadas (REIT)
Other Specialty Retail|Otras tiendas especializadas
Packaged Foods|Alimentos envasados
Packaged Foods & Meats|Alimentos envasados y carnes
Packaging & Containers|Envases y embalajes
Paper & Paper Products|Papel y derivados
Paper & Plastic Packaging Products & Materials|Envases de papel y plástico
Paper Products|Productos de papel
Passenger Airlines|Aerolíneas de pasajeros
Passenger Ground Transportation|Transporte terrestre de pasajeros
Personal Care Products|Productos de cuidado personal
Personal Services|Servicios personales
Pharmaceutical Retailers|Farmacias
Pharmaceuticals|Farmacéuticas
Pollution & Treatment Controls|Control y tratamiento de la contaminación
Property & Casualty Insurance|Seguros generales
Publishing|Editoriales
REIT—Diversified|Inmobiliarias diversificadas (REIT)
REIT—Healthcare Facilities|Inmobiliarias de salud (REIT)
REIT—Hotel & Motel|Inmobiliarias de hoteles (REIT)
REIT—Industrial|Inmobiliarias industriales (REIT)
REIT—Mortgage|Fondos hipotecarios (REIT)
REIT—Office|Inmobiliarias de oficinas (REIT)
REIT—Residential|Inmobiliarias residenciales (REIT)
REIT—Retail|Inmobiliarias de locales comerciales (REIT)
REIT—Specialty|Inmobiliarias especializadas (REIT)
Rail Transportation|Ferrocarriles
Railroads|Ferrocarriles
Real Estate Development|Desarrollo inmobiliario
Real Estate Services|Servicios inmobiliarios
Real Estate—Development|Desarrollo inmobiliario
Real Estate—Diversified|Inmobiliarias diversificadas
Recreational Vehicles|Vehículos recreativos
Regional Banks|Bancos regionales
Reinsurance|Reaseguros
Renewable Electricity|Electricidad renovable
Rental & Leasing Services|Arriendo de equipos y vehículos
Research & Consulting Services|Investigación y consultoría
Residential Construction|Construcción de viviendas
Resorts & Casinos|Resorts y casinos
Restaurants|Restaurantes
Retail REITs|Inmobiliarias de locales comerciales (REIT)
Scientific & Technical Instruments|Instrumentos científicos y técnicos
Security & Alarm Services|Seguridad y alarmas
Security & Protection Services|Seguridad y protección
Self-Storage REITs|Inmobiliarias de bodegas (REIT)
Semiconductor Equipment & Materials|Equipos y materiales para semiconductores
Semiconductor Materials & Equipment|Equipos y materiales para semiconductores
Semiconductors|Semiconductores
Shell Companies|Sociedades sin operaciones
Silver|Plata
Single-Family Residential REITs|Inmobiliarias de casas (REIT)
Soft Drinks & Non-alcoholic Beverages|Gaseosas y bebidas sin alcohol
Software—Application|Software de aplicaciones
Software—Infrastructure|Software de infraestructura
Solar|Energía solar
Specialized Consumer Services|Servicios especializados al consumidor
Specialized Finance|Finanzas especializadas
Specialty Business Services|Servicios especializados para empresas
Specialty Chemicals|Químicos especializados
Specialty Industrial Machinery|Maquinaria industrial especializada
Specialty Retail|Tiendas especializadas
Staffing & Employment Services|Personal y empleo
Steel|Acero
Systems Software|Software de sistemas
Technology Distributors|Distribuidores de tecnología
Technology Hardware, Storage & Peripherals|Equipos de computación, almacenamiento y periféricos
Telecom Services|Servicios de telecomunicaciones
Telecom Tower REITs|Inmobiliarias de torres de telecomunicaciones (REIT)
Textile Manufacturing|Fabricación textil
Thermal Coal|Carbón térmico
Timber REITs|Inmobiliarias forestales (REIT)
Tires & Rubber|Neumáticos y caucho
Tobacco|Tabaco
Tools & Accessories|Herramientas y accesorios
Trading Companies & Distributors|Comercializadoras y distribuidores
Transaction & Payment Processing Services|Procesamiento de pagos
Travel Services|Servicios de viaje
Trucking|Transporte en camión
Uranium|Uranio
Utilities—Diversified|Servicios públicos diversificados
Utilities—Independent Power Producers|Generadores independientes de electricidad
Utilities—Regulated Electric|Electricidad regulada
Utilities—Regulated Gas|Gas regulado
Utilities—Regulated Water|Agua potable regulada
Utilities—Renewable|Energía renovable
Waste Management|Gestión de residuos
Water Utilities|Agua potable
Wireless Telecommunication Services|Telefonía móvil
"""
INDUSTRIAS = dict(linea.split("|") for linea in _INDUSTRIAS.strip().splitlines())


def sector(nombre):
    return SECTORES.get(nombre, nombre)


def industria(nombre):
    """El nombre en español. Las listas de Wikipedia agregan a algunas la marca de una nota al pie, como «[5]».
    Yahoo separa con guion largo en su lista («Banks—Regional») y con guion corto en cada empresa («Banks - Regional»)."""
    if not isinstance(nombre, str):
        return nombre
    limpio = re.sub(r"\s*\[\w+\]", "", nombre).strip()
    return INDUSTRIAS.get(limpio) or INDUSTRIAS.get(re.sub(r"\s+[-–—]\s+", "—", limpio), limpio)
