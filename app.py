from openai import OpenAI
import os

# Make sure to set your API key in your environment variables
# as LLMAPI_API_KEY or OPENAI_API_KEY.
llmapi_key = "apikey_live_vwh9Jf9IklKw+KVFyEUUAuDu1fdjAdifeYHWE7DlDk0="
openai_key = os.getenv("OPENAI_API_KEY")
if llmapi_key:
    api_key = llmapi_key
    base_url = "https://api.llmapi.dev/api"
elif openai_key:
    api_key = openai_key
    base_url = None
else:
    raise EnvironmentError(
        "Set LLMAPI_API_KEY or OPENAI_API_KEY in the environment before running."
    )
client_args = {"api_key": api_key}
if base_url:
    client_args["base_url"] = base_url
client = OpenAI(**client_args)

response = client.chat.completions.create(
    model="gpt-4",
    messages=[
        {"role": "system", "content": "You are a helpful assistant."},
        {"role": "user", "content": "Who won the world series in 2020?"}
    ]
)

print(response.choices[0].message.content)