"""Library names and station library preflight."""

from __future__ import annotations

import asyncio
import sqlite3
from typing import Any, Literal

from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from autodj.backup import BackupError
from autodj.library_registry import LibraryConflict
from autodj.stations import DEFAULT_SLUG


class LibraryNameBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=80)


class CreateLibraryBody(LibraryNameBody):
    id: str = Field(min_length=1, max_length=32)


class FolderTransferBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    destination_id: str = Field(min_length=1, max_length=32)
    operation: Literal["copy", "move"]


class ConfirmFolderTransferBody(FolderTransferBody):
    preview_token: str = Field(min_length=64, max_length=64)


def install_libraries(app: FastAPI, libraries: Any, stations: Any) -> None:
    def available() -> None:
        if libraries is None:
            raise HTTPException(status_code=503, detail="Library management is not available")

    def inventory() -> dict:
        if libraries is None:
            return {"libraries": [{"id": "main", "name": "Main"}]}
        return {
            "libraries": [{"id": item.id, "name": item.name} for item in libraries.registry.list()]
        }

    @app.get("/api/libraries")
    async def list_libraries() -> dict:
        return await asyncio.to_thread(inventory)

    @app.post("/api/libraries")
    async def create_library(body: CreateLibraryBody) -> dict:
        available()
        try:
            await asyncio.to_thread(libraries.registry.create, body.id, body.name)
            await asyncio.to_thread(libraries.get, body.id)
        except LibraryConflict as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if libraries._stations is not None:
            await libraries.start()
        return await asyncio.to_thread(inventory)

    @app.post("/api/libraries/{source_id}/duplicate")
    async def duplicate_library(source_id: str, body: CreateLibraryBody) -> dict:
        available()
        try:
            await asyncio.to_thread(libraries.duplicate, source_id, body.id, body.name)
            await asyncio.to_thread(libraries.get, body.id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Library not found") from exc
        except LibraryConflict as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except (BackupError, OSError, sqlite3.Error) as exc:
            # Do not expose local paths or SQLite details from a failed snapshot.
            raise HTTPException(status_code=500, detail="Could not duplicate library") from exc
        if libraries._stations is not None:
            await libraries.start()
        return await asyncio.to_thread(inventory)

    def folder_transfer(
        source_id: str, folder_id: str, body: FolderTransferBody, token: str | None = None
    ) -> dict:
        available()
        try:
            return libraries.folder_transfer(
                stations,
                source_id,
                folder_id,
                body.destination_id,
                body.operation,
                preview_token=token,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Library or folder not found") from exc
        except LibraryConflict as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except (OSError, sqlite3.Error) as exc:
            raise HTTPException(
                status_code=500, detail="Could not complete the folder transfer"
            ) from exc

    @app.post("/api/libraries/{source_id}/folders/{folder_id}/transfer/preview")
    def preview_folder_transfer(source_id: str, folder_id: str, body: FolderTransferBody) -> dict:
        return folder_transfer(source_id, folder_id, body)

    @app.post("/api/libraries/{source_id}/folders/{folder_id}/transfer")
    def apply_folder_transfer(
        source_id: str, folder_id: str, body: ConfirmFolderTransferBody
    ) -> dict:
        return folder_transfer(source_id, folder_id, body, body.preview_token)

    @app.patch("/api/libraries/{library_id}")
    async def rename_library(library_id: str, body: LibraryNameBody) -> dict:
        available()
        try:
            await asyncio.to_thread(libraries.registry.rename, library_id, body.name)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Library not found") from exc
        except LibraryConflict as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return await asyncio.to_thread(inventory)

    @app.get("/api/libraries/{library_id}/check")
    async def check_library(library_id: str, request: Request) -> dict:
        available()
        slug = request.query_params.get("station", DEFAULT_SLUG)
        if slug not in stations.slugs():
            raise HTTPException(status_code=404, detail="Station not found")
        try:
            selected = libraries.get(library_id)
        except (KeyError, ValueError) as exc:
            raise HTTPException(status_code=404, detail="Library not found") from exc
        station = stations.editable(slug)

        def check() -> dict:
            from autodj.library_switch import library_warnings

            return {
                "running": not station.stopped,
                "saved_library_id": stations.configuration(slug).station.library_id,
                "active_library_id": station.cfg.index.library_id,
                "warnings": library_warnings(station, selected.library),
            }

        return await asyncio.to_thread(check)
