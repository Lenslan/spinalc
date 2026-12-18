package demo

import spinal.core._
import spinal.lib._

class FifoCore(dataWidth: Int, depth: Int) extends Component {
  val io = new Bundle {
    val push = slave Stream(UInt(dataWidth.bits))
    val pop  = master Stream(UInt(dataWidth.bits))
  }
  val fifo = StreamFifo(
    dataType = UInt(dataWidth.bits),
    depth = depth
  )
  fifo.io.push << io.push
  io.pop << fifo.io.pop
}
