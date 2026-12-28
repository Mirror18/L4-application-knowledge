"""RabbitMQ 事件总线：L4 跨节点任务事件广播（SSE 多节点共享）。"""
from __future__ import annotations

import asyncio
import json
import logging
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

import aio_pika

logger = logging.getLogger(__name__)

EVENTS_EXCHANGE = "aicoding.events"
L4_TASK_ROUTING_KEY = "l4.task"
L4_TASK_QUEUE_PREFIX = "l4.task.node"
DLX_EXCHANGE = "aicoding.dlx"
L4_DEAD_LETTER_QUEUE = "l4.task.node.dlq"


class RabbitMQEventBus:
    """L4 事件总线：发布/订阅 `l4.task` 路由键的持久化事件。"""

    def __init__(self, url: str) -> None:
        self.url = url
        # exchange 名来自 Nacos common.yaml `aicoding.rabbitmq.exchange`（env 可覆盖），默认 aicoding.events
        exchange = EVENTS_EXCHANGE
        try:
            import sys
            from pathlib import Path as _Path

            _root = str(_Path(__file__).resolve().parents[3])
            if _root not in sys.path:
                sys.path.insert(0, _root)
            from platform_bridge import nacos_config

            exchange = nacos_config.get("aicoding.rabbitmq.exchange", EVENTS_EXCHANGE) or EVENTS_EXCHANGE
        except Exception as exc:  # noqa: BLE001 - 配置读取失败保留默认 exchange
            logger.warning("event=degrade component=rabbitmq reason=exchange_config_unavailable fallback=%s error=%s",
                           EVENTS_EXCHANGE, exc)
        self.exchange_name = exchange
        self.instance_id = uuid.uuid4().hex
        self._connection: aio_pika.RobustConnection | None = None
        self._channel: aio_pika.abc.AbstractRobustChannel | None = None
        self._exchange: aio_pika.abc.AbstractExchange | None = None
        self._dlx_exchange: aio_pika.abc.AbstractExchange | None = None
        self._queue: aio_pika.abc.AbstractQueue | None = None
        self._consumer_task: asyncio.Task | None = None
        self._lock = asyncio.Lock()

    async def start(
        self,
        on_event: Callable[[dict[str, Any]], Awaitable[None]],
    ) -> None:
        """建立连接并为本节点声明独占队列接收所有 L4 任务事件。"""
        if self._connection is not None and not self._connection.is_closed:
            return
        self._connection = await aio_pika.connect_robust(self.url)
        self._channel = await self._connection.channel()
        await self._channel.set_qos(prefetch_count=100)
        self._exchange = await self._channel.declare_exchange(
            self.exchange_name, aio_pika.ExchangeType.TOPIC, durable=True
        )
        self._queue = await self._channel.declare_queue(
            f"{L4_TASK_QUEUE_PREFIX}.{uuid.uuid4().hex[:8]}",
            durable=False,
            auto_delete=True,
            exclusive=True,
        )
        await self._queue.bind(self._exchange, routing_key=L4_TASK_ROUTING_KEY)
        self._dlx_exchange = await self._channel.declare_exchange(
            DLX_EXCHANGE, aio_pika.ExchangeType.TOPIC, durable=True
        )
        dlq = await self._channel.declare_queue(L4_DEAD_LETTER_QUEUE, durable=True)
        await dlq.bind(self._dlx_exchange, routing_key=L4_DEAD_LETTER_QUEUE)

        async def _dead_letter(payload: object, error: str) -> None:
            try:
                if self._dlx_exchange is not None:
                    import time as _time
                    await self._dlx_exchange.publish(
                        aio_pika.Message(
                            body=json.dumps(
                                {
                                    "queue": self._queue.name if self._queue is not None else L4_TASK_QUEUE_PREFIX,
                                    "payload": payload,
                                    "error": error[:1000],
                                    "failed_at": _time.strftime("%Y-%m-%dT%H:%M:%SZ", _time.gmtime()),
                                },
                                ensure_ascii=False,
                                default=str,
                            ).encode("utf-8"),
                            content_type="application/json",
                            delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
                        ),
                        routing_key=L4_DEAD_LETTER_QUEUE,
                    )
            except Exception:  # noqa: BLE001
                logger.exception("L4 死信投递失败，消息丢弃")

        async def _on_message(message: aio_pika.abc.AbstractIncomingMessage) -> None:
            try:
                payload = json.loads(message.body.decode("utf-8"))
            except (ValueError, UnicodeDecodeError) as exc:
                logger.warning("非法 L4 MQ 事件转死信: %s", exc)
                await _dead_letter({"raw_body": message.body.decode("utf-8", errors="replace")[:4000]}, f"invalid_json: {exc}")
                await message.reject(requeue=False)
                return
            try:
                await on_event(payload)
                await message.ack()
            except Exception as exc:  # noqa: BLE001
                logger.exception("处理 L4 MQ 事件失败，转死信队列 %s", L4_DEAD_LETTER_QUEUE)
                await _dead_letter(payload, str(exc))
                await message.reject(requeue=False)

        self._consumer_task = asyncio.create_task(self._queue.consume(_on_message))

    async def stop(self) -> None:
        if self._consumer_task is not None:
            self._consumer_task.cancel()
            try:
                await self._consumer_task
            except (asyncio.CancelledError, Exception):  # noqa: BLE001
                pass
            self._consumer_task = None
        if self._connection is not None:
            await self._connection.close()
        self._connection = None
        self._channel = None
        self._exchange = None
        self._dlx_exchange = None
        self._queue = None

    async def publish_task_event(
        self,
        task_id: str,
        event: str,
        data: dict[str, Any],
        ts: str | None = None,
    ) -> None:
        """发布任务事件到 RabbitMQ（失败仅记录日志，不影响本地 SSE）。"""
        if self._exchange is None:
            return
        payload = {"task_id": task_id, "event": event, "data": data, "ts": ts, "origin": self.instance_id}
        body = json.dumps(payload, ensure_ascii=False, default=str).encode("utf-8")
        message = aio_pika.Message(
            body=body,
            content_type="application/json",
            delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
        )
        try:
            async with self._lock:
                await self._exchange.publish(
                    message, routing_key=L4_TASK_ROUTING_KEY
                )
        except Exception:  # noqa: BLE001
            logger.exception("发布 L4 MQ 事件失败")


__all__ = ["RabbitMQEventBus", "EVENTS_EXCHANGE", "L4_TASK_ROUTING_KEY", "L4_DEAD_LETTER_QUEUE"]
