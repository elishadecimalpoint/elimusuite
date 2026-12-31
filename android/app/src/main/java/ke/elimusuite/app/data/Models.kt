package ke.elimusuite.app.data

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable

@Serializable data class LoginReply(
    val token: String? = null, val user: UserRef? = null,
    @SerialName("two_factor") val twoFactor: Boolean = false, val challenge: String? = null,
    @SerialName("phone_hint") val phoneHint: String? = null, val minutes: Int = 5,
)
@Serializable data class UserRef(val id: Int = 0, val username: String = "", val name: String = "", val email: String = "")
@Serializable data class SchoolRef(val id: Int = 0, val name: String = "", val code: String = "", val motto: String = "")
@Serializable data class Features(
    val teaching: Boolean = false, val attendance: Boolean = false, val marks: Boolean = false, val timetable: Boolean = false,
    val gate: Boolean = false, val library: Boolean = false, val dashboard: Boolean = false, val learners: Boolean = false,
    val finance: Boolean = false, @SerialName("record_payment") val recordPayment: Boolean = false, val family: Boolean = false,
    val notices: Boolean = true,
)
@Serializable data class Support(val whatsapp: String = "+254728907096", val phone: String = "+254728907096")
@Serializable data class Me(
    val user: UserRef = UserRef(), val kind: String = "staff", val roles: List<String> = emptyList(), val school: SchoolRef = SchoolRef(),
    val schools: List<SchoolRef> = emptyList(), val features: Features = Features(), val support: Support = Support(),
    @SerialName("min_app_version") val minAppVersion: Int = 1, val security: Security = Security(),
)
@Serializable data class Security(
    @SerialName("sms_codes") val smsCodes: Boolean = false, val recheck: String = "not needed",
    @SerialName("transaction_codes") val transactionCodes: Boolean = false,
)
@Serializable data class CodeSent(val sent: Boolean = false, @SerialName("phone_hint") val phoneHint: String = "", val minutes: Int = 10)

// ---------------------------------------------------------------- teaching
@Serializable data class ClassItem(val id: Int, val name: String, val grade: String = "", val mine: Boolean = false, val learners: Int = 0)
@Serializable data class Classes(val classes: List<ClassItem> = emptyList())
@Serializable data class Learner(
    val id: Int, val adm: String = "", val name: String = "", @SerialName("first_name") val firstName: String = "", val gender: String = "",
    @SerialName("class") val klass: String = "", val stream: String = "", val status: String = "", val reason: String = "",
    val written: Double? = null, val project: Double? = null,
)
@Serializable data class AttendanceSheet(@SerialName("class") val klass: String = "", @SerialName("stream_id") val streamId: Int = 0,
                                         val date: String = "", val learners: List<Learner> = emptyList())
@Serializable data class Saved(val saved: Int = 0, val errors: List<String> = emptyList(), val date: String = "")
@Serializable data class Exam(val id: Int, val name: String, val grade: String = "", val term: String = "", val year: String = "",
                              val mode: String = "WRITTEN", val max: Int = 100, @SerialName("project_max") val projectMax: Int = 100)
@Serializable data class Exams(val exams: List<Exam> = emptyList())
@Serializable data class Named(val id: Int, val name: String = "", val code: String = "")
@Serializable data class ExamRef(val id: Int = 0, val name: String = "", val grade: String = "", val mode: String = "WRITTEN")
@Serializable data class MarksSheet(
    val exam: ExamRef = ExamRef(), val subjects: List<Named> = emptyList(), val streams: List<Named> = emptyList(), val subject: Named? = null,
    @SerialName("written_max") val writtenMax: Int = 100, @SerialName("project_max") val projectMax: Int = 100, val learners: List<Learner> = emptyList(),
)
@Serializable data class Lesson(val day: Int, @SerialName("day_name") val dayName: String = "", val period: String = "", val order: Int = 0,
                                val start: String = "", val end: String = "", val subject: String = "", val code: String = "",
                                val teacher: String = "", val classes: String = "", val room: String = "")
@Serializable data class Timetable(val published: Boolean = false, val name: String = "", val entries: List<Lesson> = emptyList())

// ---------------------------------------------------------------- family
@Serializable data class Child(val id: Int, val name: String = "", @SerialName("first_name") val firstName: String = "", val adm: String = "",
                               @SerialName("class") val klass: String = "", val balance: Double = 0.0)
@Serializable data class Children(val children: List<Child> = emptyList())
@Serializable data class PaymentRow(val id: Int = 0, val receipt: String = "", val date: String = "", val amount: Double = 0.0, val method: String = "")
@Serializable data class Fees(val charged: Double = 0.0, val paid: Double = 0.0, val balance: Double = 0.0, val payments: List<PaymentRow> = emptyList(),
                              @SerialName("can_pay_mpesa") val canPayMpesa: Boolean = false)
@Serializable data class DayMark(val date: String = "", val status: String = "")
@Serializable data class AttendanceSummary(val term: String = "", val present: Int = 0, val late: Int = 0, val absent: Int = 0, val excused: Int = 0,
                                           val rate: Double? = null, val recent: List<DayMark> = emptyList())
@Serializable data class ReportCardRef(val id: Int, val title: String = "", val pdf: String = "")
@Serializable data class LearnerInfo(val id: Int = 0, val name: String = "", val adm: String = "", @SerialName("class") val klass: String = "",
                                     val gender: String = "", val status: String = "", val dob: String = "", val admitted: String = "", val balance: Double? = null)
@Serializable data class ChildDetail(val learner: LearnerInfo = LearnerInfo(), val fees: Fees = Fees(), val attendance: AttendanceSummary = AttendanceSummary(),
                                     @SerialName("report_cards") val reportCards: List<ReportCardRef> = emptyList(),
                                     @SerialName("default_phone") val defaultPhone: String = "")
@Serializable data class StatementRow(val date: String = "", val item: String = "", val debit: Double = 0.0, val credit: Double = 0.0, val balance: Double = 0.0)
@Serializable data class Statement(val rows: List<StatementRow> = emptyList(), val balance: Double = 0.0)
@Serializable data class Ok(val ok: Boolean = true, val message: String = "")
@Serializable data class Notice(val id: String, val title: String = "", val body: String = "", val date: String = "", val learner: String = "",
                                val venue: String = "", val unread: Boolean = false)
@Serializable data class Notices(val items: List<Notice> = emptyList())

// ---------------------------------------------------------------- desks
@Serializable data class LearnerRef(val id: Int = 0, val name: String = "", val adm: String = "", @SerialName("class") val klass: String = "")
@Serializable data class GateResult(val ok: Boolean = false, val code: String = "", val message: String = "", val tone: String = "info",
                                    val direction: String = "", val late: Boolean = false, val learner: LearnerRef? = null)
@Serializable data class GateRecent(val time: String = "", val name: String = "", val adm: String = "", @SerialName("class") val klass: String = "",
                                    val direction: String = "", val late: Boolean = false)
@Serializable data class GateToday(val date: String = "", @SerialName("day_scholars") val dayScholars: Int = 0, val arrived: Int = 0, val left: Int = 0,
                                   val late: Int = 0, @SerialName("not_arrived") val notArrived: Int = 0, val recent: List<GateRecent> = emptyList())
@Serializable data class Loan(val title: String = "", val accession: String = "", val due: String = "", val overdue: Boolean = false)
@Serializable data class Borrower(val kind: String = "student", val id: Int = 0, val name: String = "", val detail: String = "", val loans: List<Loan> = emptyList())
@Serializable data class LibraryResult(val borrower: Borrower? = null, val message: String = "", val tone: String = "info")

// ---------------------------------------------------------------- administration
@Serializable data class AttendanceToday(val marked: Int = 0, val present: Int = 0, val absent: Int = 0, val rate: Double? = null)
@Serializable data class RecentPayment(val id: Int = 0, val receipt: String = "", val name: String = "", val amount: Double = 0.0, val date: String = "", val method: String = "")
@Serializable data class FeeKpis(val today: Double = 0.0, val week: Double = 0.0, val term: Double = 0.0, val outstanding: Double = 0.0, val recent: List<RecentPayment> = emptyList())
@Serializable data class Dashboard(val school: String = "", val date: String = "", val term: String = "", val learners: Int = 0, val girls: Int = 0, val boys: Int = 0,
                                   val staff: Int = 0, @SerialName("attendance_today") val attendanceToday: AttendanceToday = AttendanceToday(),
                                   val fees: FeeKpis? = null, @SerialName("gate_arrivals") val gateArrivals: Int? = null)
@Serializable data class StudentRow(val id: Int, val adm: String = "", val name: String = "", @SerialName("class") val klass: String = "",
                                    val status: String = "", val balance: Double? = null)
@Serializable data class Students(val total: Int = 0, val page: Int = 1, val size: Int = 30, val learners: List<StudentRow> = emptyList(),
                                  val outstanding: Double = 0.0)
@Serializable data class GuardianInfo(val name: String = "", val relationship: String = "", val phone: String = "", val email: String = "")
@Serializable data class StudentDetail(val learner: LearnerInfo = LearnerInfo(), val guardians: List<GuardianInfo> = emptyList(),
                                       val attendance: AttendanceSummary = AttendanceSummary(), val fees: Fees? = null)
@Serializable data class Payment(val id: Int = 0, val receipt: String = "", val date: String = "", val amount: Double = 0.0, val method: String = "",
                                 val reference: String = "", val status: String = "", val term: String = "", val learner: LearnerRef = LearnerRef(),
                                 @SerialName("received_by") val receivedBy: String = "", val school: String = "",
                                 @SerialName("balance_after") val balanceAfter: Double? = null)
@Serializable data class Payments(val payments: List<Payment> = emptyList())
@Serializable data class TermRef(val id: Int, val name: String = "", val current: Boolean = false)
@Serializable data class Method(val code: String, val name: String = "")
@Serializable data class Terms(val terms: List<TermRef> = emptyList(), val methods: List<Method> = emptyList())

// ---------------------------------------------------------------- menu
@Serializable data class MenuEntry(val heading: String? = null, val label: String? = null, val url: String? = null)
@Serializable data class MenuSection(val key: String = "", val title: String = "", val entries: List<MenuEntry> = emptyList())
@Serializable data class MenuData(val sections: List<MenuSection> = emptyList())
