"""Bot texts for signing in to the site or the app through Telegram (RU/UZ)."""

TEXTS = {
    'ru': {
        'contact': '📱 <b>Вход в BodySteel</b>\nНажмите «📱 Поделиться номером» под полем ввода. '
                   'По номеру мы найдём ваш аккаунт или создадим новый.',
        'confirm': '🔐 <b>Вход в BodySteel</b>\nВы входите {where} как <b>{who}</b>.\n\n'
                   'Подтверждайте, только если вы сами сейчас входите. Никому не пересылайте эту ссылку.',
        'where_web': 'на сайт',
        'where_app': 'в приложение',
        'yes': '✅ Войти',
        'no': '✖️ Это не я',
        'approved_web': '✅ Вход подтверждён. Вернитесь на сайт — он откроет ваш кабинет сам.',
        'approved_app': '✅ Вход подтверждён. Вернитесь в приложение BodySteel.',
        'open_app': '📱 Открыть приложение',
        'created': '🆕 Мы создали аккаунт BodySteel на номер {phone}.\n'
                   'Если у вас уже был аккаунт с другим номером, напишите в поддержку — перенесём заказы: {support}',
        'cancelled': 'Вход отменён. Если это были не вы, ничего делать не нужно.',
        'invalid': '⚠️ Ссылка для входа недействительна или устарела. '
                   'Нажмите «Войти через Telegram» на сайте или в приложении ещё раз.',
        'mismatch': '⚠️ Отправьте свой номер кнопкой «📱 Поделиться номером» под полем ввода. '
                    'Нужен номер Узбекистана (+998).',
        'unavailable': '⚠️ Аккаунт с этим номером недоступен. Напишите в поддержку: {support}',
    },
    'uz': {
        'contact': '📱 <b>BodySteel’ga kirish</b>\nYozish maydoni ostidagi «📱 Telefon raqamini yuborish» '
                   'tugmasini bosing. Raqam bo‘yicha hisobingizni topamiz yoki yangisini ochamiz.',
        'confirm': '🔐 <b>BodySteel’ga kirish</b>\nSiz {where} <b>{who}</b> sifatida kiryapsiz.\n\n'
                   'Faqat hozir o‘zingiz kirayotgan bo‘lsangiz tasdiqlang. Bu havolani hech kimga yubormang.',
        'where_web': 'saytga',
        'where_app': 'ilovaga',
        'yes': '✅ Kirish',
        'no': '✖️ Bu men emasman',
        'approved_web': '✅ Kirish tasdiqlandi. Saytga qayting — kabinetingiz o‘zi ochiladi.',
        'approved_app': '✅ Kirish tasdiqlandi. BodySteel ilovasiga qayting.',
        'open_app': '📱 Ilovani ochish',
        'created': '🆕 {phone} raqamiga yangi BodySteel hisobi ochildi.\n'
                   'Agar boshqa raqamda hisobingiz bo‘lgan bo‘lsa, qo‘llab-quvvatlash xizmatiga yozing — '
                   'buyurtmalarni o‘tkazib beramiz: {support}',
        'cancelled': 'Kirish bekor qilindi. Agar bu siz bo‘lmasangiz, hech narsa qilish shart emas.',
        'invalid': '⚠️ Kirish havolasi yaroqsiz yoki eskirgan. '
                   'Saytda yoki ilovada «Telegram orqali kirish» tugmasini yana bosing.',
        'mismatch': '⚠️ O‘z raqamingizni maydon ostidagi «📱 Telefon raqamini yuborish» tugmasi orqali yuboring. '
                    'O‘zbekiston raqami kerak (+998).',
        'unavailable': '⚠️ Bu raqamdagi hisob mavjud emas. Qo‘llab-quvvatlash xizmatiga yozing: {support}',
    },
}


def text(language, key, **values):
    table = TEXTS.get(language) or TEXTS['ru']
    return table[key].format(**values) if values else table[key]
