"""Controlled fault for a self-correction test. It is used by tests only and the application does not know it.

The fault is put into the first script while the provider's answer is on its way to the application. One column name
becomes a wrong one. From there everything is real: the script fails in Docker, the cleaned error goes to the Coder, and
the Coder has to find the mistake. Later answers are not touched.
"""
import json

import httpx2


class FirstScriptFault(httpx2.AsyncBaseTransport):
    def __init__(self, network, columns, wrong):
        self.network, self.columns, self.wrong = network, columns, wrong
        self.scripts = []  # every script exactly as the provider sent it
        self.injected = None

    async def handle_async_request(self, request):
        response = await self.network.handle_async_request(request)
        await response.aread()
        if response.status_code != 200 or '"revised_spec"' not in json.dumps(json.loads(request.content).get("text", {})):
            return response
        body = json.loads(response.content)
        part = next((p for item in body["output"] for p in item.get("content") or [] if p.get("type") == "output_text"), None)
        if part is None:
            return response
        answer = json.loads(part["text"])
        self.scripts.append(answer["source"])
        if len(self.scripts) > 1:
            return response
        broken = answer["source"]
        for column in self.columns:  # the first of these names that the script uses
            for quote in "\"'":
                broken = broken.replace(f"{quote}{column}{quote}", f"{quote}{self.wrong}{quote}")
            if broken != answer["source"]:
                break
        else:
            raise RuntimeError("None of the column names is in the first script, so no fault was made.")
        self.injected = answer["source"] = broken
        part["text"] = json.dumps(answer)
        return httpx2.Response(200, json=body, request=request)

    async def aclose(self):
        await self.network.aclose()
