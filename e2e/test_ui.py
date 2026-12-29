import re

import pytest
from playwright.sync_api import expect

WIDTHS = [360, 390, 430, 768, 1024, 1366, 1440, 1920]


@pytest.mark.parametrize("theme", ["light", "dark"])
@pytest.mark.parametrize("width", WIDTHS)
def test_no_overflow_on_every_width(ui, width, theme):
    u = ui(width=width, height=800 if width < 1024 else 900, theme=theme)
    p = u.page
    assert not u.overflow()
    u.say("Нас 12, офисный обед, бюджет 40 000 ₸")
    assert not u.overflow()
    u.say("сколько стоит филадельфия")
    p.get_by_role("button", name=re.compile("^В корзину")).last.click()
    p.wait_for_timeout(500)
    if width < 1280:
        p.get_by_test_id("cart-button").click()
        p.wait_for_timeout(400)
    expect(p.get_by_test_id("cart")).to_be_visible()
    assert not u.overflow()
    p.keyboard.press("Escape")
    p.wait_for_timeout(300)
    u.menu()
    p.wait_for_timeout(300)
    p.get_by_role("navigation").get_by_role("button", name=re.compile("Рестораны")).click()
    p.wait_for_timeout(400)
    p.get_by_test_id("restaurant-card").nth(4).click()
    p.get_by_test_id("dish-card").first.wait_for()
    assert not u.overflow()
    assert not u.errors


def test_order_from_first_message_to_operator(ui):
    u = ui()
    p = u.page
    msg = u.say("Сәлем! Хочу что-нибудь азиатское, нас двое, до 7 000 ₸")
    expect(msg.get_by_test_id("set-card")).to_have_count(2)
    n = p.get_by_test_id("bot-message").count()
    msg.get_by_role("button", name="Добавить набор").first.click()
    p.wait_for_function("n => document.querySelectorAll('[data-testid=bot-message]').length > n", arg=n)
    expect(p.get_by_test_id("cart-line")).to_have_count(2)
    for reply in ("нет", "доставка к 19:00", "по городу", "ул. Тестовая, 10", "наличными"):
        last = u.say(reply)
    expect(last.get_by_test_id("summary-card")).to_contain_text("19:00")
    last = u.say("подтверждаю")
    expect(last.get_by_test_id("order-card")).to_contain_text("DM-")
    expect(p.get_by_test_id("cart-line")).to_have_count(0)


def test_enter_sends_and_shift_enter_breaks_line(ui):
    p = ui().page
    p.focus("#message")
    p.keyboard.type("нас двое")
    p.keyboard.press("Shift+Enter")
    p.keyboard.type("до 7000, лагман")
    assert p.input_value("#message") == "нас двое\nдо 7000, лагман"
    p.keyboard.press("Enter")
    expect(p.get_by_test_id("user-message")).to_have_text("нас двое\nдо 7000, лагман")
    expect(p.locator("#message")).to_have_value("")


def test_cart_quantity_and_total(ui):
    u = ui()
    p = u.page
    u.say("сколько стоит плов чайханский")
    p.get_by_role("button", name=re.compile("^В корзину")).first.click()
    line = p.get_by_test_id("cart-line")
    expect(line).to_have_count(1)
    line.get_by_role("button", name=re.compile("^Больше")).click()
    expect(p.get_by_test_id("cart-total")).to_have_text(re.compile(r"от 7\s380\s₸"))          # 3390 × 2 + курьер от 600
    line.get_by_role("button", name=re.compile("^Больше")).click()
    expect(p.get_by_test_id("cart-total")).to_have_text(re.compile(r"^10\s170\s₸$"))           # бесплатно от 7000
    expect(p.get_by_test_id("delivery")).to_contain_text("Доставка бесплатная")
    p.get_by_role("radio", name="За город").click()
    expect(p.get_by_test_id("cart-total")).to_have_text(re.compile(r"от 10\s770\s₸"))
    line.get_by_role("button", name=re.compile("^Удалить")).click()
    expect(line).to_have_count(0)


def test_language_switch_without_reload(ui):
    u = ui()
    p = u.page
    p.evaluate("window.__mark = 1")
    p.get_by_role("radio", name="Қаз").click()
    expect(p.get_by_role("heading", level=1)).to_have_text("Не жейміз?")
    assert p.evaluate("window.__mark") == 1 and p.evaluate("document.documentElement.lang") == "kk"
    msg = u.say("Маған екі адамға тамақ керек")
    expect(msg).to_contain_text("2 адамға")


def test_theme_toggle(ui):
    p = ui().page
    before = p.evaluate("getComputedStyle(document.body).backgroundColor")
    p.get_by_test_id("theme").click()
    assert p.evaluate("getComputedStyle(document.body).backgroundColor") != before
    assert p.evaluate("document.documentElement.dataset.theme") == "dark"


def test_failed_message_can_be_resent(ui):
    u = ui()
    p = u.page
    p.route("**/api/chat", lambda r: r.abort())
    p.fill("#message", "лагман на двоих")
    p.keyboard.press("Enter")
    expect(p.get_by_role("alert")).to_contain_text("Не отправилось")
    p.unroute("**/api/chat")
    p.get_by_role("button", name="Отправить ещё раз").click()
    expect(p.get_by_test_id("set-card").first).to_be_visible()
    expect(p.get_by_test_id("user-message")).to_have_count(1)


def test_copy_favorites_and_details(ui):
    u = ui()
    p = u.page
    msg = u.say("есть лагман?")
    msg.get_by_role("button", name="Копировать").click()
    assert "Лагман" in p.evaluate("navigator.clipboard.readText()")
    msg.get_by_role("button", name="В избранное").first.click()
    msg.get_by_role("button", name=re.compile("^Подробнее")).first.click()
    dialog = p.get_by_test_id("dish-dialog")
    expect(dialog).to_contain_text("не полный состав")
    expect(dialog).to_contain_text("не фото блюда")
    p.keyboard.press("Escape")
    expect(dialog).to_have_count(0)
    p.get_by_role("button", name=re.compile("^Избранное")).click()
    expect(p.get_by_test_id("dish-card")).to_have_count(1)


def test_chats_history_new_and_clear(ui):
    u = ui()
    p = u.page
    u.say("лагман на двоих")
    p.get_by_role("button", name="Новый диалог").first.click()
    expect(p.get_by_role("heading", level=1)).to_have_text("Что будем есть?")
    p.get_by_test_id("history").get_by_text("лагман на двоих").click()
    expect(p.get_by_test_id("user-message")).to_have_text("лагман на двоих")
    p.reload()
    expect(p.get_by_test_id("user-message")).to_have_text("лагман на двоих")
    p.get_by_role("button", name="Очистить диалог").click()
    p.get_by_role("button", name="Да, очистить").click()
    expect(p.get_by_test_id("user-message")).to_have_count(0)


def test_every_scenario_button_works(ui):
    u = ui()
    p = u.page
    for i in range(6):
        p.get_by_test_id("scenario").nth(i).click()
        expect(p.get_by_test_id("bot-message")).to_have_count(1)
        assert "Я помогаю с едой" not in p.get_by_test_id("bot-message").inner_text()
        p.get_by_role("button", name="Новый диалог").first.click()
    assert not u.errors


def test_html_in_message_is_text(ui):
    u = ui()
    u.say("<img src=x onerror=window.hacked=1>")
    assert u.page.evaluate("window.hacked") is None


def test_closed_restaurant_is_marked(ui):
    u = ui(at="2026-12-28T09:30")
    msg = u.say("бешбармак из Sarqyt на двоих")
    expect(msg).to_contain_text("закрыт")
    expect(msg.get_by_test_id("set-card").first).to_contain_text("Ближайшая доставка")


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_text_contrast(ui, theme):
    """WCAG AA: 4.5:1 для обычного текста, 3:1 для крупного."""
    u = ui(theme=theme)
    u.say("нас двое, острое, до 8000")
    u.page.get_by_role("button", name="Добавить набор").first.click()
    u.page.get_by_test_id("cart-line").first.wait_for()
    u.page.wait_for_timeout(700)
    low = u.page.evaluate("""() => {
      const cv = document.createElement('canvas').getContext('2d', {willReadFrequently: true});
      const rgba = c => { cv.clearRect(0,0,1,1); cv.fillStyle = c; cv.fillRect(0,0,1,1); const d = cv.getImageData(0,0,1,1).data; return [d[0],d[1],d[2],d[3]/255] };
      const lum = c => { const f = c.slice(0,3).map(v => { v/=255; return v<=.03928 ? v/12.92 : ((v+.055)/1.055)**2.4 }); return .2126*f[0]+.7152*f[1]+.0722*f[2] };
      const bg = e => { const stack=[]; for (let n=e;n;n=n.parentElement) { const c=rgba(getComputedStyle(n).backgroundColor); if (c[3]>0) stack.push(c); if (c[3]===1) break }
        let out=[255,255,255]; for (const c of stack.reverse()) out=out.map((v,i)=>v*(1-c[3])+c[i]*c[3]); return out };
      const bad=[];
      for (const e of document.querySelectorAll('body *')) {
        if (![...e.childNodes].some(n=>n.nodeType===3&&n.data.trim())||e.closest('.sr-only')||e.closest(':disabled')||!e.getClientRects().length) continue;
        const s=getComputedStyle(e); let o=1; for (let n=e;n;n=n.parentElement) o*=+getComputedStyle(n).opacity;
        const b=bg(e), f=rgba(s.color).slice(0,3).map((v,i)=>v*o+b[i]*(1-o)); const [x,y]=[lum(f),lum(b)].sort((p,q)=>q-p); const r=(x+.05)/(y+.05);
        const big=parseFloat(s.fontSize)>=24||parseFloat(s.fontSize)>=18.6&&+s.fontWeight>=700;
        if (r<(big?3:4.5)) bad.push(e.textContent.trim().slice(0,30)+' '+r.toFixed(2));
      } return [...new Set(bad)] }""")
    assert not low
