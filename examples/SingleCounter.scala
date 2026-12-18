import spinal.core._

class SingleCounter(width: Int = 8) extends Component {
  val io = new Bundle {
    val enable = in Bool()
    val value  = out UInt(width.bits)
  }
  val counter = Reg(UInt(width.bits)) init(0)
  when(io.enable) {
    counter := counter + 1
  }
  io.value := counter
}

object SingleCounterVerilog extends App {
  val width = if (args.nonEmpty) args(0).toInt else 8
  SpinalVerilog(new SingleCounter(width))
}
