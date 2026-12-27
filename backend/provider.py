"""Optional Gemini native tool calling for request interpretation."""
import os
from pydantic import BaseModel, Field, field_validator
from typing import Literal

class SearchPlan(BaseModel):
    cuisine: str|None=None
    diet: Literal["veg","nonveg","jain","eggetarian"]|None=None
    allergens: list[str]=Field(default_factory=list,max_length=20)
    max_price: float|None=Field(default=None,gt=0,le=100000)
    spice_level: int|None=Field(default=None,ge=1,le=5)
    max_eta: int|None=Field(default=None,ge=1,le=240)

def interpret(text):
    key=os.getenv("GEMINI_API_KEY")
    if not key: return None, "deterministic"
    try:
        from google import genai
        from google.genai import types
        declaration=types.FunctionDeclaration(
            name="search_restaurants",
            description="Extract food search constraints from the user's request. Never authorize an order.",
            parameters_json_schema=SearchPlan.model_json_schema())
        config=types.GenerateContentConfig(
            system_instruction="Extract only constraints stated by the user. Call search_restaurants. Never infer consent or invent constraints.",
            tools=[types.Tool(function_declarations=[declaration])],
            tool_config=types.ToolConfig(function_calling_config=types.FunctionCallingConfig(
                mode="ANY",allowed_function_names=["search_restaurants"])))
        response=genai.Client(api_key=key).models.generate_content(
            model=os.getenv("GEMINI_MODEL","gemini-2.5-flash"),contents=text,config=config)
        for call in response.function_calls or []:
            if call.name=="search_restaurants":
                return SearchPlan.model_validate(dict(call.args or {})), "gemini"
    except Exception:
        import logging
        logging.getLogger(__name__).exception("Gemini unavailable; using deterministic interpreter")
    return None, "deterministic"
