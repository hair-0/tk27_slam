#include <fast_lio/mid360_reader.hpp>
#include <fast_lio/runtime_support.hpp>

#include <algorithm>
#include <array>
#include <cmath>
#include <functional>
#include <iostream>
#include <limits>
#include <stdexcept>
#include <string>
#include <vector>

namespace {
void expect(bool condition, const std::string& message) {
    if (!condition) throw std::runtime_error(message);
}
void near(double actual, double expected, const std::string& message) {
    expect(std::abs(actual - expected) < 1e-6, message);
}
template<class F> void rejects(F function) {
    bool rejected = false;
    try { function(); } catch (const std::exception&) { rejected = true; }
    expect(rejected, "Invalid input was accepted");
}
int cases = 0;
template<class F> void test(const char* name, F function) {
    try { function(); ++cases; }
    catch (const std::exception& error) { throw std::runtime_error(std::string(name) + ": " + error.what()); }
}

struct Cloud {
    static constexpr std::int64_t header = 1000000000000;
    std::vector<std::uint8_t> data;
    std::vector<fast_lio::CloudField> fields{
        {"x",0,7,1},{"y",4,7,1},{"z",8,7,1},{"intensity",12,7,1},
        {"tag",16,2,1},{"line",17,2,1},{"timestamp",18,8,1}};
    std::uint32_t width, height, row_step;
    bool big;
    explicit Cloud(std::uint32_t columns = 3, std::uint32_t rows = 1,
                   std::uint32_t padding = 0, bool big_endian = false)
        : width(columns), height(rows), row_step(columns*26+padding), big(big_endian) {
        data.resize(static_cast<std::size_t>(rows)*row_step);
        for (std::size_t i = 0; i < static_cast<std::size_t>(columns)*rows; ++i) {
            put(i,0,1.0f); put(i,4,2.0f); put(i,8,3.0f); put(i,12,40.0f+float(i));
            put(i,16,std::uint8_t(0x10)); put(i,17,std::uint8_t(i%4));
            put(i,18,double(header)+double(i)*50000000.0);
        }
    }
    template<class T> void put(std::size_t point, std::size_t offset, T value) {
        std::array<std::uint8_t,sizeof(T)> bytes;
        std::memcpy(bytes.data(),&value,sizeof(T));
        const std::uint16_t one=1;
        const bool host_big=*reinterpret_cast<const std::uint8_t*>(&one)==0;
        if (host_big!=big) std::reverse(bytes.begin(),bytes.end());
        const auto index=(point/width)*row_step+(point%width)*26+offset;
        std::copy(bytes.begin(),bytes.end(),data.begin()+index);
    }
    fast_lio::CloudView view() const { return {data.data(),data.size(),width,height,26,row_step,big}; }
    fast_lio::DecodedCloud read(fast_lio::Mid360Options options = {}) const {
        return fast_lio::read_mid360(view(),fields,header,options);
    }
};
}  // namespace

int main() {
    try {
        test("timestamp and payload stay paired", [] {
            fast_lio::TimedBuffer<std::string> buffer(2);
            buffer.push(10,"first"); buffer.push(11,"second");
            const auto sample=buffer.pop(); near(sample.stamp,10,"wrong timestamp");
            expect(sample.value=="first" && buffer.front().value=="second","payload mismatch");
        });
        test("duplicates do not change the buffer", [] {
            fast_lio::TimedBuffer<int> b(2); b.push(1,10);
            expect(b.push(1,20)==fast_lio::PushResult::duplicate && b.size()==1,"duplicate queued");
            expect(b.pop().value==10,"duplicate replaced payload");
        });
        test("backwards time and reset", [] {
            fast_lio::TimedBuffer<int> b(2); b.push(10,10);
            expect(b.push(1,1)==fast_lio::PushResult::backwards,"time regression missed");
            expect(b.front().value==10,"regression corrupted buffer"); b.clear();
            expect(b.push(1,1)==fast_lio::PushResult::accepted,"reset retained old clock");
        });
        test("overflow drops timestamp and payload together", [] {
            fast_lio::TimedBuffer<int> b(2); b.push(1,10); b.push(2,20);
            expect(b.push(3,30)==fast_lio::PushResult::dropped_oldest,"overflow not detected");
            const auto sample=b.pop(); near(sample.stamp,2,"old timestamp survived");
            expect(sample.value==20,"old payload survived");
        });
        test("million-frame buffer remains bounded", [] {
            fast_lio::TimedBuffer<int> b(7);
            for(int i=0;i<1000000;++i) b.push(i,i);
            expect(b.size()==7 && b.front().stamp==999993 && b.front().value==999993,"unbounded/mismatched buffer");
        });
        test("invalid buffer operations", [] {
            rejects([] { fast_lio::TimedBuffer<int> b(0); });
            fast_lio::TimedBuffer<int> b(1); rejects([&] { b.pop(); });
            rejects([&] { b.push(std::numeric_limits<double>::quiet_NaN(),0); });
            rejects([&] { b.push(-1,0); });
        });
        test("unaligned Livox absolute timestamp", [] {
            const auto cloud=Cloud().read(); expect(cloud.points.size()==3,"point loss");
            near(cloud.points[1].offset_ms,50,"absolute ns conversion");
            near(cloud.duration_ms,100,"scan duration"); near(cloud.points[1].intensity,41,"intensity loss");
        });
        test("big-endian point data", [] {
            const auto cloud=Cloud(3,1,0,true).read(); near(cloud.points[0].x,1,"wrong endian XYZ");
            near(cloud.points[2].offset_ms,100,"wrong endian timestamp");
        });
        test("organized cloud with row padding", [] {
            const auto cloud=Cloud(2,2,9).read(); expect(cloud.points.size()==4,"row padding decoded as points");
            near(cloud.points[3].intensity,43,"wrong second-row point");
        });
        test("missing timestamp rejected", [] {
            Cloud cloud; cloud.fields.pop_back(); rejects([&] { cloud.read(); });
        });
        test("stripped XYZ-only cloud rejected", [] {
            Cloud cloud; cloud.fields.resize(3); rejects([&] { cloud.read(); });
        });
        test("invalid field type/count/offset rejected", [] {
            Cloud a; a.fields.back().type=7; rejects([&] { a.read(); });
            Cloud b; b.fields.back().count=2; rejects([&] { b.read(); });
            Cloud c; c.fields.back().offset=25; rejects([&] { c.read(); });
        });
        test("truncated bytes rejected", [] {
            Cloud cloud; cloud.data.pop_back(); rejects([&] { cloud.read(); });
        });
        test("invalid row layout rejected", [] {
            Cloud cloud; auto view=cloud.view(); view.row_step=1;
            rejects([&] { fast_lio::read_mid360(view,cloud.fields,Cloud::header,{}); });
        });
        test("nonfinite geometry discarded", [] {
            Cloud cloud; cloud.put(1,0,std::numeric_limits<float>::quiet_NaN());
            expect(cloud.read().points.size()==2,"NaN geometry retained");
        });
        test("invalid line and return tag discarded", [] {
            Cloud cloud; cloud.put(0,17,std::uint8_t(255)); cloud.put(1,16,std::uint8_t(0x30));
            expect(cloud.read().points.size()==1,"invalid line/tag retained");
        });
        test("blind radius applied", [] {
            Cloud cloud; cloud.put(1,0,0.0f); cloud.put(1,4,0.0f); cloud.put(1,8,0.0f);
            expect(cloud.read().points.size()==2,"robot origin retained");
        });
        test("downsampling does not shorten scan duration", [] {
            Cloud cloud(6); fast_lio::Mid360Options options; options.point_filter_num=3;
            const auto result=cloud.read(options); expect(result.points.size()==2,"filter_num ignored");
            near(result.points.back().offset_ms,150,"wrong sample selection"); near(result.duration_ms,250,"lost full scan duration");
        });
        test("real timestamps sorted without angle inference", [] {
            Cloud cloud; cloud.put(0,18,double(Cloud::header)+100000000.0);
            cloud.put(1,18,double(Cloud::header)); cloud.put(2,18,double(Cloud::header)+50000000.0);
            const auto result=cloud.read(); near(result.points[0].offset_ms,0,"not sorted");
            near(result.points[2].offset_ms,100,"wrong acquisition times");
        });
        test("relative times and all four units", [] {
            const std::array<double,4> values{0.1,100,100000,100000000};
            for(int unit=0;unit<4;++unit) {
                fast_lio::Mid360Options options; options.timestamp_is_absolute=false; options.time_unit=unit;
                near(fast_lio::point_offset_ms(values[unit],0,options),100,"unit conversion");
            }
        });
        test("bad point times rejected", [] {
            fast_lio::Mid360Options options; options.timestamp_is_absolute=false;
            rejects([&] { fast_lio::point_offset_ms(-1,0,options); });
            rejects([&] { fast_lio::point_offset_ms(2000000000.0,0,options); });
            rejects([&] { fast_lio::point_offset_ms(std::numeric_limits<double>::infinity(),0,options); });
        });
        test("absolute nanosecond rounding tolerance", [] {
            fast_lio::Mid360Options options;
            near(fast_lio::point_offset_ms(1700000000000000000.0,1700000000000000100LL,options),0,"epoch rounding rejected");
        });
        test("bad preprocessing options rejected", [] {
            Cloud cloud; fast_lio::Mid360Options options;
            options.point_filter_num=0; rejects([&] { cloud.read(options); });
            options.point_filter_num=1; options.scan_lines=129; rejects([&] { cloud.read(options); });
            options.scan_lines=4; options.time_unit=5; rejects([&] { cloud.read(options); });
        });
        test("empty cloud safe", [] {
            const fast_lio::CloudView empty{nullptr,0,0,0,0,0,false};
            expect(fast_lio::read_mid360(empty,{},0,{}).points.empty(),"empty cloud not empty");
        });
        test("reflectivity alias preserved", [] {
            Cloud cloud; cloud.fields[3].name="reflectivity";
            near(cloud.read().points[0].intensity,40,"reflectivity dropped");
        });
        test("pose covariance uses position-first IKFoM ordering", [] {
            const fast_lio::Mat3 r{1,0,0,0,1,0,0,0,1};
            const auto p=[](std::size_t row,std::size_t col) { return row==col ? double(row+1) : 0.0; };
            const auto value=fast_lio::odometry_values(r,{0,0,0},{1,2,3},{0.1,0.2,0.3},{0.1,0.1,0.1},p);
            near(value.pose_covariance[0],1,"position/rotation covariance swapped");
            near(value.pose_covariance[21],4,"rotation covariance swapped");
            near(value.twist_covariance[0],13,"linear covariance missing");
            near(value.twist_covariance[21],16.1,"gyro noise/bias covariance missing");
            near(value.angular[2],2.7,"gyro bias not subtracted");
        });
        test("body velocity and world orientation covariance", [] {
            const fast_lio::Mat3 r{0,-1,0,1,0,0,0,0,1};
            const auto p=[](std::size_t row,std::size_t col) { return row==col ? double(row+1) : 0.0; };
            const auto value=fast_lio::odometry_values(r,{1,0,0},{0,0,0},{0,0,0},{0,0,0},p);
            near(value.linear[0],0,"world velocity reused"); near(value.linear[1],-1,"velocity frame wrong");
            near(value.pose_covariance[21],5,"orientation covariance not rotated");
            near(value.pose_covariance[28],4,"orientation covariance not rotated");
        });
        test("pose covariance preserves cross terms", [] {
            const fast_lio::Mat3 r{1,0,0,0,1,0,0,0,1};
            const auto p=[](std::size_t row,std::size_t col) {
                return (row==0 && col==3) || (row==3 && col==0) ? 0.25 : (row==col ? 1.0 : 0.0);
            };
            const auto value=fast_lio::odometry_values(r,{0,0,0},{0,0,0},{0,0,0},{0,0,0},p);
            near(value.pose_covariance[3],0.25,"pose cross term lost"); near(value.pose_covariance[18],0.25,"asymmetric covariance");
        });
        test("body velocity includes orientation uncertainty", [] {
            const fast_lio::Mat3 r{1,0,0,0,1,0,0,0,1};
            const auto p=[](std::size_t row,std::size_t col) { return row==col && row==4 ? 3.0 : (row==col && row==5 ? 4.0 : 0.0); };
            const auto value=fast_lio::odometry_values(r,{1,0,0},{0,0,0},{0,0,0},{0,0,0},p);
            near(value.twist_covariance[7],4,"velocity yaw uncertainty lost");
            near(value.twist_covariance[14],3,"velocity pitch uncertainty lost");
        });
        std::cout << "PASS: " << cases << " regression cases\n";
        return 0;
    } catch (const std::exception& error) {
        std::cerr << "FAIL: " << error.what() << '\n';
        return 1;
    }
}
