from fact_checker.adapters.outbound.llm.gigachat import create_gigachat_chat_model
from fact_checker.core import get_settings

s = get_settings().llm_settings
m = create_gigachat_chat_model(s)

print(m.invoke("ping"))

