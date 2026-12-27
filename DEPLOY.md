# نشر FOOTBALL IQ مجانًا (بدون كارت بنك)

## المنشور فعليًا

- **https://football-iq-s7zq.onrender.com/** — Render Free (Virginia US East)، نشر من Public Git Repository: `https://github.com/beshoy-zkria/football-iq`
- Build: Docker تلقائي (بيكتشف الـDockerfile)، مدة أول نشر ٣١ ثانية.
- ملاحظات: بينام بعد ~١٥ دقيقة خمول؛ القرص مؤقت (المحادثات/التوقعات/سجل الدقة بيضيعوا مع إعادة التشغيل، وبيانات المباريات بتتبني عند الإقلاع).
- طرق اتجربت واتقفلت: Hugging Face (Docker Spaces بقت محتاجة PRO مدفوع)، Vercel (طلب تحقق برقم موبايل).

## الطرق البديلة

المشروع جاهز للنشر: `Dockerfile` + `start.sh` + `render.yaml` + `Procfile`.
القاعدة **بتتبني تلقائيًا عند الإقلاع** من ملفات `data/raw/` (٤٠ ملف، ~٧ ميجا)،
فالاستضافات ذات القرص المؤقت مش مشكلة: كل إعادة تشغيل بتعيد البناء في ثوانٍ.

## الخيار الموصى به: Hugging Face Spaces (Docker، مجاني، بدون كارت)

1. اعمل حساب على huggingface.co بنفس الإيميل، وأكّد رسالة التأكيد.
2. New → Space → اسم `football-iq` → SDK: **Docker** → Template: **Blank** → Public.
3. ارفع ملفات المشروع (Files → Add file → Upload files، أو `git clone` للـSpace ونسخ الملفات ثم `git push`).
4. لازم ملف `README.md` بتاع الـSpace يبدأ بـ front-matter زي ده (باقي الـREADME العادي بيتحط بعده):

```yaml
---
title: FOOTBALL IQ
emoji: ⚽
colorFrom: green
colorTo: blue
sdk: docker
app_port: 7860
pinned: false
---
```

5. في Settings → متغيرات: `FOOTBALLIQ_JOURNAL=delete` (اختياري) و`PORT` مش محتاج (الـDockerfile بياخده من المنصة).
6. أول build بياخد ٣–٦ دقايق. بعدها اللينك بيكون:
   `https://<username>-football-iq.hf.space`
7. تأكد: افتح `/api/health` (لازم يرجّع `{"ok":true}`)، وبعدها افتح الصفحة واسأل سؤال عربي.

## بديل: Render (Free Web Service، بدون كارت)

1. ارفع المشروع على GitHub (ريبو خاص أو عام).
2. Render → New → Web Service → اربط الريبو → Environment: **Docker** → Plan: **Free**.
3. `render.yaml` موجود في المشروع، فممكن كمان New → Blueprint وتختار الريبو.
4. Free plan بينام بعد ~١٥ دقيقة خمول، وأول طلب بعد النوم بياخد ~٣٠–٦٠ ثانية.

## ملاحظات مهمة

- **القرص مؤقت** على الطبقتين المجانيتين: أي محادثة أو توقع بيتحفظ هيضيع مع إعادة التشغيل.
  البيانات الأساسية (المباريات) بتتعاد بناؤها من الملفات، فالتطبيق بيرجع شغال زي ما هو.
  لو عايز تحفظ المحادثات بشكل دائم: اربط تخزين خارجي (Postgres مجاني من Neon/Supabase) من `app/db.py`.
- **تحديث النتائج** بيحتاج cron يومي بينادي `python -m app.ingest` (Render: Cron Job مجاني؛ HF: Space scheduled task أو GitHub Action).
- المفاتيح (لو أضفتها لاحقًا) تتحط كـSecrets في المنصة، مش في الكود.
- مفيش أي حاجة مدفوعة مطلوبة: لا بطاقة، لا خطة، لا دومين.
