# قنّاص — يصيد أرخص سعر

موقع مقارنة أسعار قيمنق سعودي بأسلوب صحيفة بورصة.
الموقع الحي: https://qannas.alsier.workers.dev

## البنية
- `index.html` — الموقع المنشور على Cloudflare
- `collector/` — جامع أمازون + لاعب وبيانات المنتجات `products.json`
- `automation/` — موصلات المتاجر (إكسترا، كازا سوق، كانا، ميكروليس، إنفيني آرك، فيه + نون/شرف دي جي عبر Admitad وعلي إكسبريس عبر API رسمي)
- `.github/workflows/update-prices.yml` — تحديث يومي 03:00 بتوقيت السعودية

## الأسرار (GitHub Secrets فقط، لا مفاتيح في الكود)
`ADMITAD_NOON_FEED_URL`، `ADMITAD_SHARAFDG_FEED_URL`،
`ALIEXPRESS_APP_KEY`، `ALIEXPRESS_APP_SECRET`، `ALIEXPRESS_TRACKING_ID`

## ملاحظة صادقة
التحديث اليومي يحدّث `collector/products.json` في المستودع. ربط
`index.html` ليقرأ البيانات المحدثة تلقائيًا عند كل نشر هو الخطوة
التالية بعد ربط Cloudflare بالمستودع.
