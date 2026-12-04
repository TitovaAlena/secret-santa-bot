"""Всё, что делает участник: анкета, подопечный, пожелания, переписка."""

from __future__ import annotations

import logging
from typing import Any

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from santa import keyboards, texts, ui, validation
from santa.config import Config
from santa.db import Database, Participant, Room
from santa.states import JoinForm, MessageToTarget, ProfileEdit

logger = logging.getLogger(__name__)

router = Router(name="participant")


# ------------------------------------------------------------- помощники


async def _show_profile(
    message: Message, db: Database, config: Config, *, header: str | None = None
) -> None:
    """Карточка «Мои данные» с кнопками редактирования."""
    roles = await ui.roles_snapshot(db, config, ui.user_id(message))
    if roles.participation is None:
        await ui.reply(message, texts.NOT_IN_GAME)
        return
    room, participant = roles.participation
    text = texts.profile_card(room, participant)
    if header:
        text = f"{header}\n\n{text}"
    await ui.reply(message, text, reply_markup=keyboards.profile_kb())


async def _current_participation(
    db: Database, config: Config, tg_id: int
) -> tuple[Room, Participant] | None:
    roles = await ui.roles_snapshot(db, config, tg_id)
    return roles.participation


# --------------------------------------------------------------- анкета


async def start_join(
    message: Message,
    state: FSMContext,
    *,
    room: Room,
    db: Database,
    existing: Participant | None = None,
) -> None:
    """Запускает анкету. Одна и та же функция для регистрации и повторного входа."""
    await state.clear()
    await state.update_data(room_id=room.id, service_target="join")
    await state.set_state(JoinForm.full_name)

    text = texts.JOIN_STEP_NAME.format(room=texts.esc(room.title))
    if existing is not None:
        text += f"\n\nСейчас записано: <b>{texts.esc(existing.full_name)}</b>"

    await ui.reply(message, text, reply_markup=keyboards.cancel_kb())


@router.message(JoinForm.full_name, F.text)
async def on_full_name(message: Message, state: FSMContext) -> None:
    try:
        name = validation.clean_full_name(message.text)
    except validation.ValidationError as exc:
        await message.answer(f"⚠️ {exc}", parse_mode=None)
        return

    await state.update_data(full_name=name)
    await state.set_state(JoinForm.service)
    await ui.reply(
        message,
        texts.JOIN_STEP_SERVICE.format(name=texts.esc(name)),
        reply_markup=keyboards.services_kb(),
    )


@router.callback_query(F.data.startswith(keyboards.CB_SERVICE_PREFIX))
async def on_service(callback: CallbackQuery, state: FSMContext) -> None:
    """Выбор службы доставки — общий для анкеты и для редактирования адреса."""
    raw = (callback.data or "").removeprefix(keyboards.CB_SERVICE_PREFIX)
    try:
        service = validation.clean_service(raw)
    except validation.ValidationError as exc:
        await callback.answer(str(exc), show_alert=True)
        return

    data = await state.get_data()
    if data.get("room_id") is None:
        await callback.answer(
            "Анкета устарела. Откройте ссылку организатора заново.", show_alert=True
        )
        return

    await state.update_data(service=service)
    editing = data.get("service_target") == "edit"

    if editing:
        await state.set_state(ProfileEdit.address)
        current = data.get("current_address") or "не указан"
        prompt = texts.PROFILE_EDIT_ADDRESS.format(
            current=texts.esc(f"{texts.service_label(service)} — {current}")
        )
    else:
        await state.set_state(JoinForm.address)
        prompt = texts.JOIN_STEP_ADDRESS

    await callback.answer()
    if callback.message is not None:
        await ui.edit_or_answer(callback.message, prompt, reply_markup=keyboards.cancel_kb())


@router.message(JoinForm.address, F.text)
async def on_address(message: Message, state: FSMContext) -> None:
    try:
        address = validation.clean_pickup_address(message.text)
    except validation.ValidationError as exc:
        await message.answer(f"⚠️ {exc}", parse_mode=None)
        return

    await state.update_data(address=address)
    await state.set_state(JoinForm.wishes)
    await ui.reply(message, texts.JOIN_STEP_WISHES, reply_markup=keyboards.wishes_kb())


@router.message(JoinForm.wishes, F.text)
async def on_wishes(message: Message, state: FSMContext, db: Database) -> None:
    try:
        wishes = validation.clean_wishes(message.text)
    except validation.ValidationError as exc:
        await message.answer(f"⚠️ {exc}", parse_mode=None)
        return
    await state.update_data(wishes=wishes)
    await _show_join_summary(message, state, db)


@router.callback_query(F.data == keyboards.CB_WISHES_SKIP, JoinForm.wishes)
async def on_wishes_skip(
    callback: CallbackQuery, state: FSMContext, db: Database
) -> None:
    await state.update_data(wishes="")
    await callback.answer("Хорошо, без пожеланий")
    if callback.message is not None:
        await _show_join_summary(callback.message, state, db)


async def _show_join_summary(message: Message, state: FSMContext, db: Database) -> None:
    data = await state.get_data()
    room_id = data.get("room_id")
    room = await db.get_room_by_id(int(room_id)) if room_id else None
    if room is None:
        await message.answer(texts.NOT_IN_GAME, parse_mode=None)
        await state.clear()
        return

    await state.set_state(JoinForm.confirm)
    await ui.reply(
        message,
        texts.join_summary(
            name=str(data.get("full_name", "")),
            service=str(data.get("service", "")),
            address=str(data.get("address", "")),
            wishes=str(data.get("wishes", "")),
            room=room,
        ),
        reply_markup=keyboards.join_summary_kb(),
    )


@router.callback_query(F.data == keyboards.CB_FORM_CONFIRM, JoinForm.confirm)
async def on_join_confirm(
    callback: CallbackQuery, state: FSMContext, db: Database, config: Config
) -> None:
    """Сохраняем анкету и здороваемся приветствием комнаты."""
    data = await state.get_data()
    room_id = data.get("room_id")
    if not room_id:
        await callback.answer("Анкета устарела. Начните заново.", show_alert=True)
        return

    room = await db.get_room_by_id(int(room_id))
    if room is None:
        await callback.answer("Комната не найдена. Напишите организатору.", show_alert=True)
        await state.clear()
        return

    if room.is_drawn:
        existing = await db.get_participant(room.id, callback.from_user.id)
        if existing is None:
            # После жеребьёвки добавлять новых людей нельзя: у них не будет Санты.
            await state.clear()
            await callback.answer()
            if callback.message is not None:
                await ui.edit_or_answer(
                    callback.message,
                    texts.REGISTRATION_CLOSED.format(room=texts.esc(room.title)),
                )
            return

    participant = await db.upsert_participant(
        room_id=room.id,
        tg_id=callback.from_user.id,
        tg_username=callback.from_user.username,
        full_name=str(data.get("full_name", "")),
        delivery_service=str(data.get("service", "")),
        pickup_address=str(data.get("address", "")),
        wishes=str(data.get("wishes", "")),
    )
    await state.clear()
    await db.set_active_room(callback.from_user.id, room.id)

    await callback.answer(texts.JOIN_SAVED)
    if callback.message is None:
        return

    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except TelegramBadRequest:
        pass

    # Приветствие — авторский текст организатора, поэтому без HTML-разметки.
    await callback.message.answer(texts.welcome_message(room, participant), parse_mode=None)
    await ui.send_main_menu(callback.message, db, config, header=texts.JOIN_SAVED)


@router.callback_query(F.data == keyboards.CB_JOIN_START)
async def on_self_join(
    callback: CallbackQuery, state: FSMContext, db: Database, config: Config
) -> None:
    """Организатор нажал «🙋 Участвовать» в собственной комнате."""
    tg_id = callback.from_user.id
    room = await ui.organizer_active_room(db, config, tg_id)
    if room is None:
        await callback.answer(texts.NOT_ORGANIZER, show_alert=True)
        return

    existing = await db.get_participant(room.id, tg_id)
    if room.is_drawn and existing is None:
        await callback.answer()
        if callback.message is not None:
            await ui.edit_or_answer(
                callback.message,
                texts.REGISTRATION_CLOSED.format(room=texts.esc(room.title)),
            )
        return

    await callback.answer()
    if callback.message is None:
        return
    await start_join(callback.message, state, room=room, db=db, existing=existing)


@router.callback_query(F.data == keyboards.CB_JOIN_SKIP)
async def on_self_skip(callback: CallbackQuery, db: Database, config: Config) -> None:
    """Организатор выбрал «⚙️ Только управлять»."""
    await callback.answer("Хорошо, управляем игрой")
    if callback.message is not None:
        await ui.send_main_menu(callback.message, db, config)


# ------------------------------------------------------------- мои данные


@router.message(F.text == keyboards.BTN_MY_DATA)
async def on_my_data(message: Message, state: FSMContext, db: Database, config: Config) -> None:
    await state.clear()
    await _show_profile(message, db, config)


@router.callback_query(F.data == keyboards.CB_PROFILE_NAME)
async def on_edit_name_start(
    callback: CallbackQuery, state: FSMContext, db: Database, config: Config
) -> None:
    participation = await _current_participation(db, config, callback.from_user.id)
    if participation is None:
        await callback.answer(texts.NOT_IN_GAME, show_alert=True)
        return
    room, participant = participation

    await state.clear()
    await state.update_data(room_id=room.id, participant_id=participant.id)
    await state.set_state(ProfileEdit.name)
    await callback.answer()
    if callback.message is not None:
        await ui.edit_or_answer(
            callback.message,
            texts.PROFILE_EDIT_NAME.format(current=texts.esc(participant.full_name)),
            reply_markup=keyboards.cancel_kb(),
        )


@router.callback_query(F.data == keyboards.CB_PROFILE_ADDRESS)
async def on_edit_address_start(
    callback: CallbackQuery, state: FSMContext, db: Database, config: Config
) -> None:
    participation = await _current_participation(db, config, callback.from_user.id)
    if participation is None:
        await callback.answer(texts.NOT_IN_GAME, show_alert=True)
        return
    room, participant = participation

    await state.clear()
    await state.update_data(
        room_id=room.id,
        participant_id=participant.id,
        service_target="edit",
        current_address=participant.pickup_address,
    )
    await state.set_state(ProfileEdit.service)
    await callback.answer()
    if callback.message is not None:
        current = (
            f"{texts.service_label(participant.delivery_service)} — "
            f"{participant.pickup_address}"
        )
        await ui.edit_or_answer(
            callback.message,
            texts.PROFILE_EDIT_ADDRESS.format(current=texts.esc(current)),
            reply_markup=keyboards.services_kb(),
        )


@router.callback_query(F.data == keyboards.CB_PROFILE_WISHES)
async def on_edit_wishes_start(
    callback: CallbackQuery, state: FSMContext, db: Database, config: Config
) -> None:
    participation = await _current_participation(db, config, callback.from_user.id)
    if participation is None:
        await callback.answer(texts.NOT_IN_GAME, show_alert=True)
        return
    room, participant = participation

    await state.clear()
    await state.update_data(room_id=room.id, participant_id=participant.id)
    await state.set_state(ProfileEdit.wishes)
    await callback.answer()
    if callback.message is not None:
        await ui.edit_or_answer(
            callback.message,
            texts.PROFILE_EDIT_WISHES.format(
                current=texts.esc(participant.wishes) or "<i>пусто</i>"
            ),
            reply_markup=keyboards.cancel_kb(),
        )


@router.message(ProfileEdit.name, F.text)
async def on_edit_name(
    message: Message, state: FSMContext, db: Database, config: Config
) -> None:
    data = await state.get_data()
    participant_id = data.get("participant_id")
    try:
        name = validation.clean_full_name(message.text)
    except validation.ValidationError as exc:
        await message.answer(f"⚠️ {exc}", parse_mode=None)
        return

    await db.update_participant(int(participant_id), full_name=name)
    await state.clear()
    await _show_profile(message, db, config, header=texts.PROFILE_UPDATED)


@router.message(ProfileEdit.address, F.text)
async def on_edit_address(
    message: Message, state: FSMContext, db: Database, config: Config
) -> None:
    data = await state.get_data()
    participant_id = data.get("participant_id")
    try:
        address = validation.clean_pickup_address(message.text)
    except validation.ValidationError as exc:
        await message.answer(f"⚠️ {exc}", parse_mode=None)
        return

    await db.update_participant(
        int(participant_id),
        delivery_service=str(data.get("service", "other")),
        pickup_address=address,
    )
    await state.clear()
    await _show_profile(message, db, config, header=texts.PROFILE_UPDATED)


@router.message(ProfileEdit.wishes, F.text)
async def on_edit_wishes(
    message: Message, state: FSMContext, db: Database, config: Config
) -> None:
    data = await state.get_data()
    participant_id = data.get("participant_id")
    try:
        wishes = validation.clean_wishes(message.text)
    except validation.ValidationError as exc:
        await message.answer(f"⚠️ {exc}", parse_mode=None)
        return

    await db.update_participant(int(participant_id), wishes=wishes)
    await state.clear()
    await _show_profile(message, db, config, header=texts.PROFILE_UPDATED)


# --------------------------------------------------------------- подопечный


@router.message(F.text == keyboards.BTN_TARGET)
async def on_my_target(
    message: Message, state: FSMContext, db: Database, config: Config
) -> None:
    await state.clear()
    participation = await _current_participation(db, config, ui.user_id(message))
    if participation is None:
        await ui.reply(message, texts.NOT_IN_GAME)
        return

    room, participant = participation
    if not room.is_drawn:
        await ui.reply(message, texts.TARGET_NOT_YET)
        return

    target = await db.get_target(room.id, participant.id)
    if target is None:
        await ui.reply(message, texts.TARGET_MISSING)
        return

    await ui.reply(message, texts.target_card(target, room))


# --------------------------------------------------- анонимные сообщения


async def _start_compose(
    message: Message,
    state: FSMContext,
    *,
    room: Room,
    participant: Participant,
    peer: Participant,
    header_kind: str,
    prompt: str,
) -> None:
    """Готовит диалог отправки сообщения конкретному человеку."""
    await state.clear()
    await state.update_data(
        room_id=room.id,
        participant_id=participant.id,
        peer_id=peer.id,
        header_kind=header_kind,
    )
    await state.set_state(MessageToTarget.composing)
    await message.answer(prompt, reply_markup=keyboards.cancel_kb(), parse_mode=None)


@router.message(F.text == keyboards.BTN_WRITE)
async def on_write(message: Message, state: FSMContext, db: Database, config: Config) -> None:
    """Написать подопечному (я — Санта)."""
    participation = await _current_participation(db, config, ui.user_id(message))
    if participation is None:
        await ui.reply(message, texts.NOT_IN_GAME)
        return

    room, participant = participation
    if not room.is_drawn:
        await ui.reply(message, texts.TARGET_NOT_YET)
        return

    target = await db.get_target(room.id, participant.id)
    if target is None:
        await ui.reply(message, texts.TARGET_MISSING)
        return

    await _start_compose(
        message,
        state,
        room=room,
        participant=participant,
        peer=target,
        header_kind=ui.HEADER_ANON,
        prompt=texts.WRITE_PROMPT,
    )


def _room_id_from_callback(data: str | None, prefix: str) -> int | None:
    """Достаёт id комнаты из callback_data вида «rply:s:12».

    None — старая кнопка без комнаты или испорченные данные.
    """
    raw = (data or "").removeprefix(prefix)
    return int(raw) if raw.isdigit() else None


async def _reply_context(
    db: Database, config: Config, tg_id: int, data: str | None, prefix: str
) -> tuple[Room, Participant] | None:
    """Комната и участие человека для ответной кнопки.

    room_id приходит от клиента, поэтому проверяем на сервере, что человек
    действительно связан с этой комнатой и зарегистрирован в ней. Ответ уйдёт
    Санте из той игры, в которой пришло сообщение, даже если активную комнату
    человек уже переключил.

    Старые кнопки (без комнаты) работают как раньше — по активной комнате.
    """
    room_id = _room_id_from_callback(data, prefix)
    if room_id is None:
        return await _current_participation(db, config, tg_id)

    if not await ui.can_access_room(db, tg_id, room_id):
        return None

    room = await db.get_room_by_id(room_id)
    if room is None:
        return None

    participant = await db.get_participant(room.id, tg_id)
    if participant is None:
        return None

    return room, participant


@router.callback_query(F.data.startswith(keyboards.CB_REPLY_SANTA_PREFIX))
@router.callback_query(F.data == keyboards.CB_REPLY_SANTA_LEGACY)
async def on_reply_to_santa(
    callback: CallbackQuery, state: FSMContext, db: Database, config: Config
) -> None:
    """Подопечный отвечает своему Санте: имя Санты не раскрывается."""
    context = await _reply_context(
        db, config, callback.from_user.id, callback.data, keyboards.CB_REPLY_SANTA_PREFIX
    )
    if context is None:
        await callback.answer(texts.NO_SANTA_YET, show_alert=True)
        return

    room, participant = context
    if not room.is_drawn:
        await callback.answer(texts.NO_SANTA_YET, show_alert=True)
        return

    santa = await db.get_santa_of(room.id, participant.id)
    if santa is None:
        await callback.answer(texts.NO_SANTA_YET, show_alert=True)
        return

    await callback.answer()
    if callback.message is None:
        return
    await _start_compose(
        callback.message,
        state,
        room=room,
        participant=participant,
        peer=santa,
        header_kind=ui.HEADER_REPLY,
        prompt=texts.REPLY_PROMPT,
    )


@router.callback_query(F.data.startswith(keyboards.CB_REPLY_TARGET_PREFIX))
@router.callback_query(F.data == keyboards.CB_REPLY_TARGET_LEGACY)
async def on_reply_to_target(
    callback: CallbackQuery, state: FSMContext, db: Database, config: Config
) -> None:
    """Санта отвечает ещё раз после сообщения от подопечного."""
    context = await _reply_context(
        db, config, callback.from_user.id, callback.data, keyboards.CB_REPLY_TARGET_PREFIX
    )
    if context is None:
        await callback.answer(texts.NO_TARGET_YET, show_alert=True)
        return

    room, participant = context
    if not room.is_drawn:
        await callback.answer(texts.NO_TARGET_YET, show_alert=True)
        return

    target = await db.get_target(room.id, participant.id)
    if target is None:
        await callback.answer(texts.NO_TARGET_YET, show_alert=True)
        return

    await callback.answer()
    if callback.message is None:
        return
    await _start_compose(
        callback.message,
        state,
        room=room,
        participant=participant,
        peer=target,
        header_kind=ui.HEADER_ANON,
        prompt=texts.WRITE_PROMPT,
    )


def _draft_from_message(message: Message) -> tuple[dict[str, Any], str] | None:
    """Превращает сообщение в черновик и текст-превью. None — формат не поддержан."""
    if message.photo:
        caption = validation.clean_target_caption(message.caption)
        file_id = message.photo[-1].file_id
        return ui.photo_draft(file_id, caption), texts.message_preview_photo(caption)

    if message.text:
        text = validation.clean_target_message(message.text)
        return ui.text_draft(text), texts.message_preview_text(text)

    return None


@router.message(MessageToTarget.composing)
async def on_compose(message: Message, state: FSMContext) -> None:
    try:
        result = _draft_from_message(message)
    except validation.ValidationError as exc:
        await message.answer(f"⚠️ {exc}", parse_mode=None)
        return

    if result is None:
        await message.answer(texts.WRITE_UNSUPPORTED, parse_mode=None)
        return

    draft, preview = result
    await state.update_data(draft=draft)
    await state.set_state(MessageToTarget.confirm)
    await ui.reply(message, preview, reply_markup=keyboards.send_preview_kb())


@router.callback_query(F.data == keyboards.CB_SEND_AGAIN, MessageToTarget.confirm)
async def on_send_again(callback: CallbackQuery, state: FSMContext) -> None:
    await state.update_data(draft=None)
    await state.set_state(MessageToTarget.composing)
    await callback.answer()
    if callback.message is not None:
        await ui.edit_or_answer(callback.message, texts.WRITE_PROMPT)


@router.callback_query(F.data == keyboards.CB_SEND_CONFIRM, MessageToTarget.confirm)
async def on_send_confirm(
    callback: CallbackQuery, state: FSMContext, db: Database, bot: Bot
) -> None:
    data = await state.get_data()
    draft = data.get("draft")
    peer_id = data.get("peer_id")
    room_id = data.get("room_id")
    header_kind = str(data.get("header_kind") or ui.HEADER_ANON)

    if not draft or not peer_id or not room_id:
        await state.clear()
        await callback.answer("Черновик потерялся, начните заново.", show_alert=True)
        return

    peer = await db.get_participant_by_id(int(peer_id))
    if peer is None:
        await state.clear()
        await callback.answer(texts.TARGET_MISSING, show_alert=True)
        return

    try:
        await ui.deliver_message(
            bot, peer.tg_id, draft, room_id=int(room_id), header_kind=header_kind
        )
    except TelegramForbiddenError:
        await state.clear()
        await callback.answer(texts.MESSAGE_DELIVERY_FAILED, show_alert=True)
        return
    except TelegramBadRequest as exc:
        logger.warning("Не удалось доставить сообщение %s: %s", peer.tg_id, exc)
        await state.clear()
        await callback.answer(texts.MESSAGE_DELIVERY_FAILED, show_alert=True)
        return

    await db.log_message(int(room_id), callback.from_user.id, peer.tg_id, str(draft["kind"]))
    await state.clear()
    await callback.answer(texts.MESSAGE_SENT)
    if callback.message is not None:
        await ui.edit_or_answer(callback.message, texts.MESSAGE_SENT)
