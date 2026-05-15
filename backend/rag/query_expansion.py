# backend/rag/query_expansion.py

AUTOMOTIVE_EXPANSIONS = {
    # Cooling & Climate
    "ac": "air conditioning climate control cooling hvac temperature",
    "cooling": "radiator coolant temperature overheating thermostat",
    "heat": "heating heater climate temperature warm",
    
    # Electrical System
    "battery": "battery electrical charging alternator starter power",
    "won't start": "no start dead battery starter cranking ignition",
    "check engine": "check engine malfunction indicator light MIL CEL",
    "electrical": "electrical wiring fuse relay circuit",
    
    # Warning Lights
    "warning light": "warning light indicator dashboard symbol gauge",
    "abs": "abs antilock brake system traction control stability",
    "airbag": "airbag light srs supplemental restraint system",
    "tpms": "tpms tire pressure monitoring system warning",
    
    # Fluids & Maintenance
    "oil": "engine oil lubrication oil level check dipstick",
    "transmission": "transmission gearbox shifting ATF fluid gear",
    "brake fluid": "brake fluid hydraulic braking system reservoir",
    
    # Braking System
    "brake": "brake braking pad disc rotor caliper master cylinder",
    
    # Engine
    "engine": "engine motor combustion power performance running",
    "smoke": "smoke exhaust emissions burning oil coolant",
    "noise": "noise sound knocking rattling vibration",
    
    # Maintenance
    "service": "service maintenance interval schedule inspection",
    "reset": "reset clear initialize procedure system",
}

def expand_query_smart(query: str, vehicle_brand: str = None) -> str:
    """
    Expands user query with synonyms and brand-specific terms.
    """
    query_lower = query.lower()
    expanded = query
    
    # 1. General Automotive Expansions
    for keyword, expansion in AUTOMOTIVE_EXPANSIONS.items():
        if keyword in query_lower:
            expanded += f" {expansion}"
            
    # 2. Brand Specific Expansions
    if vehicle_brand:
        brand_terms = {
            "porsche": "PCM instrument cluster PASM PDK",
            "audi": "MMI virtual cockpit quattro drive select",
            "volkswagen": "MIB infotainment DSG bluemotion",
            "mg": "iSMART connectivity pilot",
            "skoda": "infotainment smartlink",
        }
        
        brand_lower = vehicle_brand.lower()
        for brand, terms in brand_terms.items():
            if brand in brand_lower:
                expanded += f" {terms}"
                break
    
    return expanded