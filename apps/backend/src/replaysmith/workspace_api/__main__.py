import uvicorn

from replaysmith.workspace_api import config

if __name__ == "__main__":
    uvicorn.run("replaysmith.workspace_api.app:app", host=config.HOST, port=config.PORT, log_level="info")
