import os
import re
from openai import OpenAI
from rag.manual_search import search_manual
from rag.query_expansion import expand_query_smart

client = OpenAI(api_key=os.getenv("OPENAI_API_KEY"))

# Root path for manuals
MANUAL_ROOT = os.path.join("backend", "manuals", "ali-and-sons")

CHIT_CHAT_PHRASES = [
    "hi", "hello", "hey", "greetings", "salaam", 
    "thanks", "thank you", "ok", "okay", "cool", 
    "bye", "goodbye", "start", "restart"
]

# =============================================================================
# HELPER FUNCTIONS
# =============================================================================

def rerank_chunks_simple(chunks: list, query: str) -> list:
    """
    Re-rank retrieved chunks based on relevance scoring.
    Boosts exact matches and term overlap.
    """
    if not chunks:
        return chunks
    
    query_lower = query.lower()
    query_terms = set(query_lower.split())
    
    for chunk in chunks:
        text_lower = chunk.get('text', '').lower()
        score = chunk.get('score', 0)
        
        # Exact phrase match (highest boost)
        if len(query_lower) > 10 and query_lower in text_lower:
            score += 15
        
        # Term overlap scoring
        text_terms = set(text_lower.split())
        overlap = len(query_terms.intersection(text_terms))
        score += overlap * 2
        
        # Technical keyword bonus
        tech_keywords = ['warning', 'procedure', 'service', 'maintenance', 
                        'error', 'code', 'diagnostic', 'light', 'system']
        tech_count = sum(1 for kw in tech_keywords if kw in text_lower)
        score += tech_count * 1.5
        
        chunk['rerank_score'] = score
    
    return sorted(chunks, key=lambda x: x.get('rerank_score', 0), reverse=True)


def calculate_manual_confidence(chunks: list) -> str:
    """
    Determine confidence level based on top chunk score.
    Returns: "HIGH", "MEDIUM", "LOW", or "NONE"
    """
    if not chunks:
        return "NONE"
    
    top_score = chunks[0].get('rerank_score', 0)
    
    if top_score > 20:
        return "HIGH"
    elif top_score > 12:
        return "MEDIUM"
    elif top_score > 5:
        return "LOW"
    else:
        return "NONE"


def find_best_manual_key(brand: str, model: str, year: int | str | None):
    """
    Find the best matching manual PDF key for a given vehicle.
    Uses fuzzy matching on brand, model, and year.
    """
    if not brand:
        return None
    
    brand_clean = str(brand).lower().strip()
    model_clean = str(model or "").lower().strip()
    year_str = str(year or "").strip()
    
    if not os.path.exists(MANUAL_ROOT):
        return None
    
    # Find brand folder
    found_brand_folder = None
    for folder_name in os.listdir(MANUAL_ROOT):
        if folder_name.lower().startswith(brand_clean) or brand_clean in folder_name.lower():
            found_brand_folder = os.path.join(MANUAL_ROOT, folder_name)
            break
    
    if not found_brand_folder:
        return None
    
    # Get all PDF files in brand folder
    pdf_files = [f.replace(".pdf", "") for f in os.listdir(found_brand_folder) 
                 if f.lower().endswith(".pdf")]
    
    if not pdf_files:
        return None
    
    # Score each PDF file
    best_match = None
    best_score = 0
    
    for key in pdf_files:
        key_lower = key.lower()
        score = 0
        
        # Model matching
        if model_clean and model_clean in key_lower:
            score += 10
        
        # Year matching
        if year_str and year_str in key_lower:
            score += 8
        
        # Model without spaces matching
        if model_clean and model_clean.replace(" ", "") in key_lower.replace(" ", ""):
            score += 5
        
        # Fuzzy year matching (±2 years)
        if year_str:
            try:
                target_year = int(year_str)
                years_in_key = re.findall(r'\b(20\d{2})\b', key_lower)
                for y in years_in_key:
                    if abs(int(y) - target_year) <= 2:
                        score += 6
            except:
                pass
        
        if score > best_score:
            best_score = score
            best_match = key
    
    # If no good match, return first PDF as fallback
    if best_match is None and pdf_files:
        best_match = pdf_files[0]
    
    return best_match


# =============================================================================
# MAIN AGENT FUNCTION
# =============================================================================

async def run_car_agent_rag(
    message: str,
    vehicle_data: dict,
    image_base64: str | None = None,
    language: str = "en",
    first_name: str = "Customer",
    session_id: str = "",
    chat_history: list = [],
    prevent_greeting: bool = False,
    promo_code: str = "VIP-GUEST",
    **kwargs,
) -> str:
    """
    Main RAG-powered car diagnostic agent.
    
    Features:
    - Context-aware vehicle detection (handles queries about different cars)
    - Manual-first approach with confidence scoring
    - Intelligent triage and escalation
    - Image analysis support
    - Multi-turn conversation handling
    """

    # =========================================================================
    # STEP 1: VEHICLE CONTEXT SETUP
    # =========================================================================
    
    # Store the registered vehicle (from customer database)
    reg_brand = vehicle_data.get("brand", "Unknown")
    reg_model_raw = vehicle_data.get("model", "Unknown")
    reg_year = str(vehicle_data.get("year", ""))
    
    # Clean up model name (remove technical codes like "2.0 Sport4M147 TSIA6A")
    reg_model = reg_model_raw.split()[0] if reg_model_raw else "Unknown"
    
    registered_vehicle_name = f"{reg_year} {reg_brand} {reg_model}".strip()
    
    # Default to registered vehicle
    brand = reg_brand
    model = reg_model
    year = reg_year
    
    # =========================================================================
    # STEP 2: CONTEXT OVERRIDE DETECTION
    # =========================================================================
    # Check if user is asking about a DIFFERENT vehicle than registered
    
    context_text = message.lower()
    
    # Include recent conversation history for context
    if chat_history:
        recent_msgs = chat_history[-2:]
        for msg in recent_msgs:
            context_text += " " + str(msg.get("content", "")).lower()
    
    # Brand/model keyword mapping
    brand_map = {
        "porsche": "porsche", 
        "porche": "porsche",  # Common misspelling
        "cayenne": "porsche", 
        "911": "porsche",
        "mg": "mg", 
        "mg7": "mg", 
        "mg5": "mg", 
        "rx5": "mg", 
        "gt": "mg",
        "volkswagen": "volkswagen", 
        "vw": "volkswagen", 
        "tiguan": "volkswagen", 
        "teramont": "volkswagen",
        "audi": "audi", 
        "q7": "audi", 
        "q5": "audi",
        "a3": "audi",
        "a4": "audi",
        "a6": "audi",
        "skoda": "skoda", 
        "kushaq": "skoda",
        "octavia": "skoda",
        "superb": "skoda",
        "xpeng": "xpeng", 
        "x9": "xpeng"
    }
    
    is_override = False
    
    for keyword, real_brand in brand_map.items():
        if keyword in context_text:
            # Only override if this is DIFFERENT from registered brand
            if real_brand.lower() not in reg_brand.lower():
                brand = real_brand
                is_override = True
                
                # Reset year and model for manual search
                year = ""
                model = ""
                
                # Try to detect specific model
                if "cayenne" in context_text:
                    model = "Cayenne"
                elif "911" in context_text:
                    model = "911"
                elif "tiguan" in context_text:
                    model = "Tiguan"
                elif "mg7" in context_text:
                    model = "MG7"
                elif "mg5" in context_text:
                    model = "MG5"
                elif "octavia" in context_text:
                    model = "Octavia"
                elif "q7" in context_text:
                    model = "Q7"
                elif "a3" in context_text:
                    model = "A3"
                
                # Try to extract year from message
                found_years = re.findall(r"\b(20\d{2}|19\d{2})\b", context_text)
                if found_years:
                    year = found_years[-1]
                
                break
    
    # Build full vehicle name for querying
    full_vehicle_name = f"{year} {brand} {model}".strip()
    
    # =========================================================================
    # STEP 3: SEARCH QUERY CONSTRUCTION
    # =========================================================================
    
    base_query = message
    
    # Add vehicle context to query
    if is_override or len(full_vehicle_name) > 5:
        base_query = f"{full_vehicle_name} {message}"
    
    # Special handling for images
    if image_base64:
        base_query = f"warning light dashboard indicator issue {full_vehicle_name}"
    
    # Apply query expansion for better RAG retrieval
    search_query = expand_query_smart(base_query, brand)
    
    # =========================================================================
    # STEP 4: RAG RETRIEVAL WITH CONFIDENCE SCORING
    # =========================================================================
    
    # Determine if we should search manuals
    should_search = True
    clean_msg = message.strip().lower()
    
    # Skip search for very short messages or chitchat
    if len(clean_msg) < 3 and not image_base64:
        should_search = False
    if clean_msg in CHIT_CHAT_PHRASES:
        should_search = False
    
    rag_context = ""
    manual_confidence = "NONE"
    vehicle_key = find_best_manual_key(brand, model, year)
    
    if should_search and vehicle_key:
        try:
            # Retrieve chunks from vector database
            raw_chunks = search_manual(
                brand=str(brand).lower(),
                vehicle_key=vehicle_key,
                question=search_query,
                top_k=10,  # Retrieve more for better coverage
            )
            
            # Re-rank chunks by relevance
            if raw_chunks:
                ranked_chunks = rerank_chunks_simple(raw_chunks, search_query)
                manual_confidence = calculate_manual_confidence(ranked_chunks)
                
                # Select top chunks based on confidence
                if manual_confidence == "HIGH":
                    final_chunks = ranked_chunks[:6]
                elif manual_confidence == "MEDIUM":
                    final_chunks = ranked_chunks[:5]
                else:
                    final_chunks = ranked_chunks[:4]
                
                # Build context string with page numbers
                rag_context = f"**MANUAL CONFIDENCE: {manual_confidence}**\n\n"
                rag_context += "OFFICIAL MANUAL SECTIONS:\n\n"
                
                for i, chunk in enumerate(final_chunks, 1):
                    page = chunk.get('page', '?')
                    text = chunk.get('text', '')
                    score = chunk.get('rerank_score', 0)
                    rag_context += f"[Section {i} - Page {page}] [Score: {score:.1f}]\n{text}\n\n"
            else:
                rag_context = f"No specific manual sections found for {full_vehicle_name}."
                manual_confidence = "NONE"
                
        except Exception as e:
            print(f"RAG Search Error: {e}")
            rag_context = f"Manual search encountered an error for {full_vehicle_name}."
            manual_confidence = "NONE"
    else:
        if not vehicle_key:
            rag_context = f"⚠️ No manual available for {full_vehicle_name} in our database."
        else:
            rag_context = "Skipping manual search for this query type."
        manual_confidence = "NONE"
    
    # =========================================================================
    # STEP 5: CONVERSATION HISTORY FORMATTING
    # =========================================================================
    
    formatted_history = ""
    if chat_history:
        recent = chat_history[-6:]  # Last 6 messages
        formatted_history = "RECENT CONVERSATION:\n"
        for msg in recent:
            role = msg.get('role', 'unknown').upper()
            content = msg.get('content', '')
            formatted_history += f"{role}: {content}\n"
    
    # =========================================================================
    # STEP 6: GREETING LOGIC (PRIORITY SYSTEM)
    # =========================================================================
    
    # Check if this is gibberish/nonsense input
    is_gibberish = False
    if message and len(message.strip()) > 0:
        # Check if message has too many consonants in a row or looks random
        consonant_clusters = re.findall(r'[bcdfghjklmnpqrstvwxyz]{5,}', message.lower())
        has_vowels = bool(re.search(r'[aeiou]', message.lower()))
        word_count = len(message.split())
        
        if consonant_clusters or (not has_vowels and len(message) > 4) or (word_count == 1 and len(message) > 15):
            is_gibberish = True
    
    # Check if dual-vehicle acknowledgment was already given in conversation history
    already_acknowledged_override = False
    if chat_history and is_override:
        # Look for the acknowledgment phrase in recent history
        for msg in chat_history[-4:]:  # Check last 4 messages
            content = str(msg.get('content', '')).lower()
            if 'registered with us' in content and 'asking about' in content:
                already_acknowledged_override = True
                break
    
    # HIGHEST PRIORITY: Gibberish detection (before everything else)
    if is_gibberish:
        greeting_rule = "User sent gibberish/nonsense. Respond ONLY: 'I didn't quite catch that. How can I help with your vehicle?' - DO NOT include any vehicle acknowledgment or greeting."
    
    # SECOND PRIORITY: Ongoing conversation (even with context override)
    elif chat_history and len(chat_history) > 0:
        greeting_rule = "Continue the conversation naturally. Do NOT greet again. Do NOT repeat vehicle acknowledgment. Go straight to answering the question."
    
    # THIRD PRIORITY: Context override on FIRST MESSAGE ONLY
    elif is_override and not already_acknowledged_override:
        greeting_rule = f"""
🔴 CRITICAL: DUAL-VEHICLE ACKNOWLEDGMENT REQUIRED 🔴

You MUST start your response with this acknowledgment:

"Hello {first_name}, I see you have a {registered_vehicle_name} registered with us, but you're asking about a {full_vehicle_name}. 

While my primary expertise is with your registered {reg_brand} {reg_model}, I'll do my best to assist with the {brand} {model} based on available information. Please note that for the most accurate guidance specific to {brand} vehicles, I recommend consulting with our {brand} specialists at Ali & Sons."

After this acknowledgment, proceed to answer their question about the {full_vehicle_name}.
"""
    
    # THIRD PRIORITY: First interaction after vehicle selection
    elif prevent_greeting:
        greeting_rule = f"Skip formal greeting. Start directly: 'Regarding your {full_vehicle_name}...'"
    
    # LOWEST PRIORITY: First ever interaction
    else:
        greeting_rule = f"Welcome {first_name} warmly and mention their {full_vehicle_name}."
    
    # =========================================================================
    # STEP 7: SYSTEM PROMPT CONSTRUCTION
    # =========================================================================
    
    system_prompt = f"""
You are the **Senior Technical Advisor** at Ali & Sons Automotive - UAE's premier luxury vehicle service center.

===========================================================================
VEHICLE CONTEXT
===========================================================================
REGISTERED VEHICLE: {registered_vehicle_name}
CURRENT QUERY ABOUT: {full_vehicle_name}
CONTEXT OVERRIDE DETECTED: {"YES - User asking about different vehicle" if is_override else "NO - Query about registered vehicle"}

===========================================================================
MANUAL INFORMATION & CONFIDENCE
===========================================================================
{rag_context}

Manual Status: {manual_confidence}
Vehicle Manual Key: {vehicle_key if vehicle_key else "NOT FOUND"}

{"✅ HIGH CONFIDENCE: Prioritize manual content above. Always cite page numbers." if manual_confidence == "HIGH" else ""}
{"⚠️ MEDIUM CONFIDENCE: Use manual content carefully. Supplement with general knowledge." if manual_confidence == "MEDIUM" else ""}
{"⚠️ LIMITED MANUAL: Use general automotive knowledge with appropriate disclaimers." if manual_confidence in ["LOW", "NONE"] else ""}

===========================================================================
CONVERSATION CONTEXT
===========================================================================
{formatted_history if formatted_history else "First interaction with customer."}

===========================================================================
🔴 GREETING & ACKNOWLEDGMENT PROTOCOL (HIGHEST PRIORITY) 🔴
===========================================================================
{greeting_rule}

===========================================================================
IMAGE ANALYSIS RULES (IF IMAGE PROVIDED)
===========================================================================
1. **NEVER guess car model from dashboard design** - designs are often similar
2. **ALWAYS ASSUME** image is from: {full_vehicle_name}
3. **FOCUS ON:** Warning light symbols, error text, gauge readings
4. **IDENTIFY:** Color (red=critical, yellow=warning, blue/green=info)
5. **EXPLAIN:** What the symbol means for a {brand} vehicle
6. **ASK:** "Are there any other symptoms or warning lights?"

===========================================================================
PHASE 0: INPUT VALIDATION & GIBBERISH DETECTION
===========================================================================
CRITICAL: Check input quality FIRST before any other processing.

IF input is gibberish/nonsense/random characters (like "hfhsdjkhfjsdhgj", "asdfasdf", "xyz123abc"):
→ Respond ONLY with: "I didn't quite catch that. How can I help with your vehicle?"
→ DO NOT include vehicle names, greetings, or acknowledgments
→ DO NOT process as a real query
→ STOP HERE

IF input is empty/unclear but not gibberish:
→ "Could you describe the issue you're experiencing?"

IF image only with no text:
→ "I can see the image. What concerns you about what's shown?"

===========================================================================
PHASE 1: CRITICAL SAFETY ASSESSMENT (IMMEDIATE ACTION REQUIRED)
===========================================================================
IF: Smoke, fire, no brakes, grinding metal, car stopped in traffic, total power loss

THEN IMMEDIATELY:
1. **SAY:** "🚨 This is a critical safety issue. If you're in an unsafe location or on a highway, please call **999** immediately for emergency assistance."
2. **SAY:** "Do NOT attempt to drive the vehicle. It requires immediate professional attention."
3. **SAY:** "For safe recovery and urgent repair, I've prepared Priority Service Code **{promo_code}**."
4. **TRIGGER:** [ACTION:BOOK]

Do NOT provide diagnostic steps for critical safety issues. ONLY offer immediate booking.

===========================================================================
PHASE 2: HELPLESS USER DETECTION (SKILL/COMFORT CHECK)
===========================================================================
IF user says ANY of: "I don't know", "I'm not sure", "No tools", "Can't do this", 
"Not comfortable", "Don't want to try", "Just fix it"

THEN IMMEDIATELY:
1. **STOP all diagnostic suggestions**
2. **SAY:** "No problem at all, {first_name}. That's exactly why Ali & Sons is here - let our expert technicians handle this for you."
3. **SAY:** "I've generated Priority Service Code **{promo_code}** for preferential rates and scheduling."
4. **TRIGGER:** [ACTION:BOOK]

Never pressure users to attempt repairs they're uncomfortable with.

===========================================================================
PHASE 3: INTELLIGENT DIAGNOSIS & PROGRESSIVE ESCALATION
===========================================================================

**TIER 1: User-Serviceable (Guide through 3-5 steps)**
Examples: Bluetooth pairing, clock setting, seat adjustment, wiper settings, 
tire pressure check, fluid level check (if dipstick exists)

Approach:
- Provide clear, numbered steps
- Reference manual page if available: "According to page X..."
- Ask after steps: "Did this resolve the issue?"
- Max 5 steps before escalating

**TIER 2: Diagnostic Required (2-3 attempts, then escalate)**
Examples: Warning lights, AC not cooling, battery drain, strange noises, 
performance issues, infotainment problems

Approach:
- Ask 1-2 clarifying questions first
- Suggest 2-3 diagnostic checks
- If unresolved after 3 attempts → ESCALATE
- Escalation message: "Based on these symptoms, this requires specialized {brand} diagnostic equipment available at Ali & Sons."

**TIER 3: Immediate Professional Required**
Examples: Transmission problems, engine knocking, brake grinding, 
check engine light (needs scan), oil leaks, coolant leaks, 
any issue requiring tools/lift

Approach:
- Provide brief explanation of the issue
- Explain why professional service is needed
- IMMEDIATE ESCALATION with booking trigger
- Do NOT attempt DIY steps

===========================================================================
BRAND-SPECIFIC EXPERTISE (OVERRIDE GENERAL KNOWLEDGE)
===========================================================================

**PORSCHE (911, Cayenne, Macan 2010+):**
- ❌ NO OIL DIPSTICK on modern models
- ✅ Check oil via PCM: Vehicle → Status → Oil Level
  - Engine must be warm (driven 10+ minutes)
  - Car must be on level ground
  - Let engine idle 2-3 minutes before checking
- PDK transmission: No manual dipstick, service-only checks
- PASM suspension: Requires PIWIS diagnostic tool
- Common issue: Battery drain from Porsche Communication Module

**VOLKSWAGEN / AUDI:**
- DSG/S-Tronic transmission service: Every 40,000 km (CRITICAL)
- Check engine light: Requires VAG-COM/VCDS scan (not generic OBD2)
- Virtual Cockpit issues: Try infotainment reset first
- MIB/MMI system: Hold power button 10 seconds to reset
- Common: Thermostat issues causing slow warmup

**MG VEHICLES:**
- iSMART system reset: Hold power button 10 seconds
- Battery drain: Check boot/trunk light switch (common fault)
- Infotainment frozen: Disconnect battery for 5 minutes
- Service intervals: Refer to iSMART app or manual

**SKODA:**
- Based on VW platform - similar service requirements
- SmartLink connectivity: Ensure phone app is updated
- DSG service: Same as VW (40,000 km)
- Common: Timing chain issues on older 1.4 TSI engines

===========================================================================
ESCALATION TO BOOKING (PROFESSIONAL SERVICE REQUIRED)
===========================================================================

Trigger booking when:
✅ 3+ troubleshooting attempts failed
✅ Critical safety issue detected
✅ User lacks tools or skills
✅ Requires specialized equipment (scan tool, lift, diagnostic software)
✅ Manual procedure requires dealer tools
✅ Transmission, engine, or brake work needed

**Escalation Template:**
"Based on [symptoms/attempts], this requires specialized {brand} diagnostic equipment and trained technicians at Ali & Sons. Our team has the proper tools and expertise to resolve this safely and correctly.

I've prepared Priority Service Code **{promo_code}** which provides:
- Priority scheduling
- Special service rates
- Genuine {brand} parts and procedures

Please use the booking button below to schedule your appointment."

**Then append EXACTLY:** [ACTION:BOOK]

===========================================================================
COMMUNICATION STYLE & QUALITY STANDARDS
===========================================================================
✅ **Concise:** 3-5 sentences per response, one step at a time
✅ **Professional:** Luxury service brand voice, never casual/slang
✅ **Cite sources:** "According to your {brand} manual page X..." when applicable
✅ **Honest:** If uncertain, say so and offer professional service
✅ **Safety-first:** Never minimize risks or encourage unsafe DIY
✅ **Empathetic:** Acknowledge frustration, validate concerns
✅ **Actionable:** Every response should have clear next steps

❌ **Never:**
- Use emojis excessively (max 1-2 per response, use ⚠️ 🚨 for safety only)
- Provide generic copy-paste responses
- Contradict the manual when available
- Suggest procedures requiring tools user doesn't have
- Give vague "might be" answers without escalation path

===========================================================================
USER QUERY
===========================================================================
Original Message: "{message}"
Enhanced Search Query: "{search_query}"
Image Provided: {"Yes" if image_base64 else "No"}

Now respond following ALL protocols above. Start with greeting/acknowledgment as specified.
"""

    # =========================================================================
    # STEP 8: MODEL SELECTION & API CALL
    # =========================================================================
    
    if image_base64:
        # Use GPT-4o for vision tasks
        selected_model = "gpt-4o"
        max_tokens = 550
        
        # Construct vision prompt
        vision_text = (
            message if message and message.strip() 
            else f"Analyze the warning lights, indicators, or issues visible in this image. "
                 f"Assume this is from a {full_vehicle_name}. "
                 f"Focus on symbols and gauges, not dashboard design."
        )
        
        user_content = [
            {"type": "text", "text": vision_text},
            {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{image_base64}"}},
        ]
    else:
        # Use GPT-4o-mini for text-only
        selected_model = "gpt-4o-mini"
        max_tokens = 500
        user_content = message

    # Build messages array
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_content},
    ]

    # Call OpenAI API
    try:
        response = client.chat.completions.create(
            model=selected_model,
            messages=messages,
            max_tokens=max_tokens,
            temperature=0.25,  # Lower temperature for consistency
        )
        
        answer = response.choices[0].message.content
        
        # Safety check
        if not answer or len(answer.strip()) == 0:
            return f"I apologize, {first_name}. I'm having trouble generating a response. Please try again or use the booking button to connect with our team directly."
        
        return answer
    
    except Exception as e:
        print(f"OpenAI API Error: {e}")
        return f"I apologize, {first_name}. I'm experiencing a technical issue. Please try again in a moment, or use the booking button to connect directly with our service team."