import re
import time

import pygame as pg


def initial_menu(session):
    """Choose an experiment ID and Mock/Live mode before loading the trial."""
    session.screen = pg.display.set_mode((960, 540))
    pg.display.set_caption("Эксперимент — настройки запуска")
    pg.mouse.set_visible(True)
    session.font = pg.font.SysFont("arial", 30)
    session.small_font = pg.font.SysFont("arial", 19)
    title_font = pg.font.SysFont("arial", 34, bold=True)
    screen = session.screen
    font = session.font
    small_font = session.small_font

    participant_id = ""
    selected_mode = "mock"
    input_active = True
    error = ""
    input_rect = pg.Rect(170, 165, 620, 58)
    mock_rect = pg.Rect(170, 270, 295, 105)
    live_rect = pg.Rect(495, 270, 295, 105)
    start_rect = pg.Rect(330, 410, 300, 62)
    clock = pg.time.Clock()
    pg.key.start_text_input()

    def valid_id(value):
        return re.fullmatch(r"[A-Za-z0-9_]{1,8}", value) is not None

    def render_text(text, face, color, center):
        surface = face.render(text, True, color)
        screen.blit(surface, surface.get_rect(center=center))

    try:
        while True:
            for event in pg.event.get():
                if event.type == pg.QUIT:
                    raise SystemExit
                if event.type == pg.KEYDOWN:
                    if event.key == pg.K_ESCAPE:
                        raise SystemExit
                    if event.key == pg.K_BACKSPACE and input_active:
                        participant_id = participant_id[:-1]
                        error = ""
                    elif event.key in (pg.K_RETURN, pg.K_KP_ENTER):
                        if valid_id(participant_id):
                            return participant_id, selected_mode == "mock"
                        error = "Введите ID от 1 до 8 символов: буквы, цифры или _"
                elif event.type == pg.TEXTINPUT and input_active:
                    for char in event.text:
                        if char.isascii() and (char.isalnum() or char == "_") and len(participant_id) < 8:
                            participant_id += char
                    error = ""
                elif event.type == pg.MOUSEBUTTONDOWN and event.button == 1:
                    if input_rect.collidepoint(event.pos):
                        input_active = True
                    elif mock_rect.collidepoint(event.pos):
                        selected_mode = "mock"
                        input_active = False
                    elif live_rect.collidepoint(event.pos):
                        selected_mode = "live"
                        input_active = False
                    elif start_rect.collidepoint(event.pos):
                        if valid_id(participant_id):
                            return participant_id, selected_mode == "mock"
                        error = "Сначала введите ID эксперимента / участника"
                    else:
                        input_active = False

            screen.fill("#0b1220")
            card = pg.Rect(64, 28, 832, 484)
            pg.draw.rect(screen, "#111c2e", card, border_radius=22)
            pg.draw.rect(screen, "#263750", card, width=1, border_radius=22)
            render_text("ЭКСПЕРИМЕНТ: ПЛАН ЭВАКУАЦИИ", title_font, "#f2f6fc", (480, 82))
            render_text("Введите номер / ID и выберите режим запуска", small_font, "#aebdd0", (480, 126))

            label = small_font.render("Номер эксперимента / ID участника", True, "#dce6f2")
            screen.blit(label, (170, 142))
            pg.draw.rect(screen, "#0b1321", input_rect, border_radius=10)
            pg.draw.rect(screen, "#43c7b7" if input_active else "#40516a", input_rect, width=2, border_radius=10)
            shown = participant_id if participant_id else "например, P001"
            shown_color = "#f4f7fb" if participant_id else "#74849a"
            value = font.render(shown, True, shown_color)
            screen.blit(value, (input_rect.x + 18, input_rect.y + 10))
            if input_active and int(time.time() * 2) % 2 == 0:
                cursor_x = input_rect.x + 18 + value.get_width() + 3
                pg.draw.line(screen, "#43c7b7", (cursor_x, input_rect.y + 12),
                             (cursor_x, input_rect.bottom - 12), 2)

            render_text("РЕЖИМ", small_font, "#dce6f2", (480, 247))
            for rect, mode, heading, description in (
                (mock_rect, "mock", "MOCK", "Без трекера · тестовая запись"),
                (live_rect, "live", "LIVE", "Подключение к EyeLink"),
            ):
                selected = selected_mode == mode
                bg = "#12342f" if selected else "#0b1321"
                border = "#43c7b7" if selected else "#40516a"
                pg.draw.rect(screen, bg, rect, border_radius=14)
                pg.draw.rect(screen, border, rect, width=2, border_radius=14)
                render_text(heading, font, "#f2f6fc" if selected else "#b9c8da",
                            (rect.centerx, rect.y + 34))
                render_text(description, small_font, "#aebdd0", (rect.centerx, rect.y + 73))

            button_color = "#1c8d7e" if valid_id(participant_id) else "#39485d"
            pg.draw.rect(screen, button_color, start_rect, border_radius=14)
            pg.draw.rect(screen, "#70e0d1" if valid_id(participant_id) else "#4e5b6e",
                         start_rect, width=1, border_radius=14)
            render_text("НАЧАТЬ ЭКСПЕРИМЕНТ", small_font, "white", start_rect.center)
            if error:
                render_text(error, small_font, "#ff9c9c", (480, 489))
            else:
                render_text("Enter — запуск · Esc — выход", small_font, "#74849a", (480, 489))

            pg.display.flip()
            clock.tick(30)
    finally:
        pg.key.stop_text_input()
