//! Pluggable local suggestion, intentionally unable to access ticket contents.

#[derive(Clone, Copy)]
pub enum Topic {
    Access,
    Equipment,
    General,
}

pub enum Language {
    Arabic,
    English,
}

pub struct DraftInput {
    pub topic: Topic,
    pub language: Language,
}

pub trait DraftProvider {
    fn draft(&self, input: DraftInput) -> String;
}

pub struct OfflineTemplate;
impl DraftProvider for OfflineTemplate {
    fn draft(&self, x: DraftInput) -> String {
        match (x.topic, x.language) {
            (Topic::Access, Language::Arabic) => {
                "مرحباً، هل يمكنك ذكر الخطوة التي تظهر عندها المشكلة ونص رسالة الخطأ؟ لا ترسل كلمة المرور أو رمز التحقق."
            }
            (Topic::Equipment, Language::Arabic) => {
                "مرحباً، هل يمكنك وصف العطل ومتى بدأ؟ إذا بدا الجهاز غير آمن، توقّف عن استخدامه وأبلغ الفريق المختص."
            }
            (Topic::General, Language::Arabic) => {
                "مرحباً، شكراً لتواصلك. هل يمكنك توضيح ما حدث وما كنت تتوقعه؟ لا ترسل معلومات شخصية حساسة."
            }
            (Topic::Access, Language::English) => {
                "Hello, could you share the step where the issue appears and the error message? Please don't share passwords or verification codes."
            }
            (Topic::Equipment, Language::English) => {
                "Hello, could you describe the fault and when it started? If the equipment seems unsafe, stop using it and let the responsible team know."
            }
            (Topic::General, Language::English) => {
                "Hello, thanks for getting in touch. Could you describe what happened and what you expected? Please don't include sensitive personal information."
            }
        }.to_owned()
    }
}

pub fn enabled() -> bool {
    matches!(
        crate::settings::Mode::load(),
        Ok(crate::settings::Mode::Demo)
    ) && std::env::var("HELPDESK_DRAFT_PROVIDER").as_deref() == Ok("offline-template")
}
