"""
Модуль генерации корпоративных HTML-шаблонов писем RMS.
Все шаблоны выполнены в едином табличном стиле эталона RMS.html:
- Полностью табличная вёрстка без картинок (не блокируется Outlook)
- Фирменная шапка: фиолетовый блок RMS (#7700FF) + тёмный заголовок (#3A4150)
- Выделенный акцентный блок (#F8F2FF с левой полосой #7700FF)
- Кнопка действия #7700FF (VML + HTML)
- Светло-серая информационная карточка (#F9F9FA) с параметрами доступа / ссылками
- Без смайликов и эмодзи, с экранированием пользовательских данных (XSS-safe)
"""
import html
import os
from typing import Any, Dict, List, Optional


def get_default_base_url() -> str:
    return os.environ.get("RMS_BASE_URL", "http://rms-poc-sandbox.apps.stage.rt.ru").rstrip("/")


def _escape_paragraphs(paragraphs: Optional[List[str]]) -> str:
    if not paragraphs:
        return ""
    blocks = []
    for idx, text in enumerate(paragraphs):
        margin_bottom = "14px" if idx < len(paragraphs) - 1 else "0"
        safe_text = html.escape(str(text), quote=True)
        blocks.append(f'<p style="margin:0 0 {margin_bottom};">{safe_text}</p>')
    return "\n              ".join(blocks)


def _render_info_card(info_items: Optional[List[Dict[str, Any]]]) -> str:
    if not info_items:
        return ""

    rows_html = []
    total = len(info_items)
    for idx, item in enumerate(info_items):
        label = html.escape(str(item.get("label", "")), quote=True)
        raw_val = str(item.get("value", ""))
        is_link = bool(item.get("is_link", False))
        is_code = bool(item.get("is_code", False))
        is_raw_html = bool(item.get("is_raw_html", False))

        if is_link:
            safe_href = html.escape(raw_val, quote=True)
            val_html = f'<a href="{safe_href}" style="color:#7700FF;text-decoration:underline;word-break:break-all;">{safe_href}</a>'
            val_style = "font-size:14px;line-height:20px;"
        elif is_code:
            safe_code = html.escape(raw_val, quote=True)
            val_html = (
                '<span style="display:inline-block;padding:4px 10px;'
                'background-color:#EEF0F4;border-radius:3px;'
                'font-family:Consolas,Monaco,monospace;font-size:14px;'
                f'line-height:20px;font-weight:bold;color:#101828;word-break:break-all;">{safe_code}</span>'
            )
            val_style = "font-size:14px;line-height:22px;"
        elif is_raw_html:
            val_html = raw_val
            val_style = "font-size:13px;line-height:20px;color:#262E3D;"
        else:
            val_html = html.escape(raw_val, quote=True)
            val_style = "font-size:14px;line-height:20px;color:#101828;font-weight:bold;"

        top_pad = "16px" if idx == 0 else "0"
        bottom_pad = "16px" if idx == total - 1 else "14px"

        rows_html.append(f"""                <tr>
                  <td style="padding:{top_pad} 18px 4px 18px;font-family:Arial,Helvetica,sans-serif;font-size:12px;line-height:16px;color:#797E8B;">
                    {label}
                  </td>
                </tr>
                <tr>
                  <td style="padding:0 18px {bottom_pad} 18px;font-family:Arial,Helvetica,sans-serif;{val_style}">
                    {val_html}
                  </td>
                </tr>""")

    return f"""          <tr>
            <td class="px" style="padding:0 32px 8px 32px;">
              <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" bgcolor="#F9F9FA" style="background-color:#F9F9FA;">
{chr(10).join(rows_html)}
              </table>
            </td>
          </tr>"""


def render_rms_email_template(
    title: str,
    preheader: str = "",
    greeting: str = "Добрый день!",
    body_paragraphs: Optional[List[str]] = None,
    deadline_text: Optional[str] = None,
    callout_label: Optional[str] = None,
    cta_text: Optional[str] = "Перейти в систему RMS",
    cta_url: Optional[str] = None,
    info_items: Optional[List[Dict[str, Any]]] = None,
    sign_off_company: str = "RMS",
    hero_image_url: Optional[str] = None,
    footer_note: Optional[str] = None,
) -> str:
    """
    Генерирует единый табличный Outlook-совместимый HTML письма без изображений в стиле RMS.html.
    Параметр hero_image_url оставлен для обратной совместимости сигнатуры и намеренно не рендерится.
    """
    _ = hero_image_url
    safe_title = html.escape(title, quote=True)
    safe_preheader = html.escape(preheader or title, quote=True)
    safe_company = html.escape(sign_off_company or "RMS", quote=True)
    safe_footer = html.escape(
        footer_note
        or "Это автоматическое сервисное уведомление. Пожалуйста, не отвечайте на данное письмо.",
        quote=True,
    )

    all_paragraphs: List[str] = []
    if greeting:
        all_paragraphs.append(greeting)
    if body_paragraphs:
        all_paragraphs.extend(body_paragraphs)
    body_html = _escape_paragraphs(all_paragraphs)

    callout_html = ""
    if deadline_text:
        safe_callout_label = html.escape(callout_label or "ВАЖНО", quote=True)
        safe_deadline = html.escape(deadline_text, quote=True)
        callout_html = f"""          <tr>
            <td class="px" style="padding:18px 32px 0 32px;">
              <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" bgcolor="#F8F2FF" style="background-color:#F8F2FF;">
                <tr>
                  <td width="4" bgcolor="#7700FF" style="width:4px;background-color:#7700FF;font-size:0;line-height:0;">&nbsp;</td>
                  <td style="padding:12px 16px;font-family:Arial,Helvetica,sans-serif;">
                    <div style="font-size:11px;line-height:16px;font-weight:bold;letter-spacing:0.4px;color:#5A00C0;">{safe_callout_label}</div>
                    <div style="padding-top:2px;font-size:16px;line-height:22px;font-weight:bold;color:#101828;">{safe_deadline}</div>
                  </td>
                </tr>
              </table>
            </td>
          </tr>"""

    cta_html = ""
    if cta_text and cta_url:
        safe_cta_text = html.escape(cta_text, quote=True)
        safe_cta_url = html.escape(cta_url, quote=True)
        cta_html = f"""          <tr>
            <td class="px" style="padding:22px 32px 26px 32px;">
              <!--[if mso]>
              <v:roundrect xmlns:v="urn:schemas-microsoft-com:vml" xmlns:w="urn:schemas-microsoft-com:office:word" href="{safe_cta_url}" style="height:44px;v-text-anchor:middle;width:230px;" arcsize="8%" stroke="f" fillcolor="#7700FF">
                <w:anchorlock/>
                <center style="color:#ffffff;font-family:Arial,sans-serif;font-size:15px;font-weight:bold;">{safe_cta_text}</center>
              </v:roundrect>
              <![endif]-->
              <!--[if !mso]><!-->
              <table role="presentation" cellpadding="0" cellspacing="0" border="0">
                <tr>
                  <td align="center" bgcolor="#7700FF" style="background-color:#7700FF;border-radius:4px;">
                    <a href="{safe_cta_url}" style="display:inline-block;padding:12px 22px;font-family:Arial,Helvetica,sans-serif;font-size:15px;line-height:20px;font-weight:bold;color:#ffffff;text-decoration:none;">{safe_cta_text}</a>
                  </td>
                </tr>
              </table>
              <!--<![endif]-->
            </td>
          </tr>"""

    info_card_html = _render_info_card(info_items)

    return f"""<!DOCTYPE html>
<html lang="ru">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta http-equiv="X-UA-Compatible" content="IE=edge">
  <title>{safe_title}</title>
  <style>
    @media only screen and (max-width: 620px) {{
      .container {{ width: 100% !important; }}
      .px {{ padding-left: 20px !important; padding-right: 20px !important; }}
    }}
  </style>
</head>
<body style="margin:0;padding:0;background-color:#f4f4f5;">
  <div style="display:none;max-height:0;overflow:hidden;mso-hide:all;">
    {safe_preheader}
  </div>
  <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" bgcolor="#f4f4f5" style="background-color:#f4f4f5;">
    <tr>
      <td align="center" style="padding:28px 12px;">
        <table role="presentation" class="container" width="600" cellpadding="0" cellspacing="0" border="0" bgcolor="#ffffff" style="width:600px;max-width:600px;background-color:#ffffff;">
          <tr>
            <td>
              <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">
                <tr>
                  <td width="92" align="center" bgcolor="#7700FF" style="width:92px;background-color:#7700FF;padding:18px 10px;font-family:Arial,Helvetica,sans-serif;font-size:18px;line-height:22px;font-weight:bold;color:#ffffff;letter-spacing:0.6px;">
                    RMS
                  </td>
                  <td bgcolor="#3A4150" style="background-color:#3A4150;padding:16px 22px;font-family:Arial,Helvetica,sans-serif;font-size:16px;line-height:22px;color:#ffffff;">
                    {safe_title}
                  </td>
                </tr>
              </table>
            </td>
          </tr>
          <tr>
            <td class="px" style="padding:28px 32px 0 32px;font-family:Arial,Helvetica,sans-serif;font-size:15px;line-height:23px;color:#101828;">
              {body_html}
            </td>
          </tr>
{callout_html}
{cta_html}
{info_card_html}
          <tr>
            <td class="px" style="padding:20px 32px 28px 32px;font-family:Arial,Helvetica,sans-serif;font-size:15px;line-height:22px;color:#101828;">
              С уважением,<br>Команда {safe_company}
            </td>
          </tr>
        </table>
        <table role="presentation" class="container" width="600" cellpadding="0" cellspacing="0" border="0" style="width:600px;max-width:600px;">
          <tr>
            <td align="center" style="padding:16px 12px 0 12px;font-family:Arial,Helvetica,sans-serif;font-size:12px;line-height:18px;color:#797E8B;">
              {safe_company} &middot; Recruitment Management System<br>
              {safe_footer}
            </td>
          </tr>
        </table>
      </td>
    </tr>
  </table>
</body>
</html>"""


def get_recruiter_weekly_reminder_html(base_url: Optional[str] = None) -> str:
    """
    Генерирует еженедельное письмо рекрутерам (пятница 13:00 МСК) по эталону RMS.html.
    """
    system_url = (base_url or get_default_base_url()).rstrip("/")
    full_url = f"{system_url}/"
    instruction_html = (
        "\\\\ks.rt.ru\\<wbr>RT\\<wbr>Общая\\<wbr>Локальные\\<wbr>"
        "БАЗА_ЗНАНИЙ\\<wbr>Рекрутинг\\<wbr>RMS в системе"
    )
    return render_rms_email_template(
        title="Заполнение отчётности в RMS",
        preheader="Срок заполнения отчёта по вакансиям — сегодня до 14.00 по мск.",
        greeting="Добрый день!",
        body_paragraphs=[
            "Напоминаем о необходимости заполнить отчёт по вакансиям за текущую неделю."
        ],
        callout_label="СРОК ЗАПОЛНЕНИЯ",
        deadline_text="Сегодня до 14.00 по мск",
        cta_text="Перейти в систему RMS",
        cta_url=full_url,
        info_items=[
            {"label": "Система", "value": full_url, "is_link": True},
            {"label": "Инструкция по работе в системе", "value": instruction_html, "is_raw_html": True},
        ],
        sign_off_company="RMS",
        footer_note="Вы получили это письмо, так как являетесь ответственным рекрутером в системе RMS.",
    )


def get_registration_email_html(
    full_name: str, email: str, password: str, base_url: Optional[str] = None
) -> str:
    """
    Генерирует письмо о регистрации нового пользователя в едином табличном стиле RMS.html.
    """
    system_url = (base_url or get_default_base_url()).rstrip("/")
    full_url = f"{system_url}/"
    return render_rms_email_template(
        title="Регистрация в системе RMS",
        preheader="Ваши учётные данные для доступа в систему управления подбором персонала RMS.",
        greeting=f"Здравствуйте, {full_name}!",
        body_paragraphs=[
            "Для вас создана учётная запись в системе управления подбором персонала RMS."
        ],
        callout_label="ПЕРВЫЙ ВХОД В СИСТЕМУ",
        deadline_text="Система потребует сменить временный пароль на собственный постоянный.",
        cta_text="Войти в систему RMS",
        cta_url=full_url,
        info_items=[
            {"label": "Логин (Email)", "value": email},
            {"label": "Временный пароль", "value": password, "is_code": True},
            {"label": "Система", "value": full_url, "is_link": True},
        ],
        sign_off_company="RMS",
        footer_note="Вы получили это письмо, так как для вас создана учётная запись в системе RMS.",
    )


def get_welcome_email_html(
    full_name: str, email: str, password: str, base_url: Optional[str] = None
) -> str:
    """
    Алиас для get_registration_email_html (обратная совместимость).
    """
    return get_registration_email_html(
        full_name=full_name, email=email, password=password, base_url=base_url
    )


def get_password_reset_email_html(
    full_name: str, email: str, password: str, base_url: Optional[str] = None
) -> str:
    """
    Генерирует письмо со сбросом пароля в едином табличном стиле RMS.html.
    """
    system_url = (base_url or get_default_base_url()).rstrip("/")
    full_url = f"{system_url}/"
    return render_rms_email_template(
        title="Сброс пароля в RMS",
        preheader="Ваш временный пароль для входа в систему RMS.",
        greeting=f"Здравствуйте, {full_name}!",
        body_paragraphs=[
            "Ваш пароль от учётной записи в системе RMS был сброшен. Используйте новый временный пароль для входа."
        ],
        callout_label="СМЕНА ПАРОЛЯ ПРИ ВХОДЕ",
        deadline_text="При входе система потребует задать новый постоянный пароль.",
        cta_text="Войти в систему RMS",
        cta_url=full_url,
        info_items=[
            {"label": "Логин (Email)", "value": email},
            {"label": "Новый временный пароль", "value": password, "is_code": True},
            {"label": "Система", "value": full_url, "is_link": True},
        ],
        sign_off_company="RMS",
        footer_note="Это автоматическое сервисное уведомление. Если вы не запрашивали сброс пароля, обратитесь к администратору RMS.",
    )
